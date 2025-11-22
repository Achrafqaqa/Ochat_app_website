const socket = io();

const localVideo = document.getElementById('localVideo');
const remoteVideo = document.getElementById('remoteVideo');
const startButton = document.getElementById('startButton');
const nextButton = document.getElementById('nextbutton');

let localStream;
let peerConnection;
let currentRoom;
let isInitiator = false;

// إعدادات خوادم STUN (مهمة للاتصال عبر الإنترنت)
const rtcConfig = {
    iceServers: [
        { urls: 'stun:stun.l.google.com:19302' },
        { urls: 'stun:stun1.l.google.com:19302' }
    ]
};

// 1. الحصول على الفيديو والصوت عند فتح الصفحة
async function getMedia() {
    try {
        localStream = await navigator.mediaDevices.getUserMedia({ video: true, audio: true });
        localVideo.srcObject = localStream;
    } catch (err) {
        console.error('Error accessing media devices.', err);
        alert("يرجى السماح بالوصول للكاميرا والميكروفون");
    }
}
getMedia();

// 2. التعامل مع الأزرار
startButton.addEventListener('click', () => {
    startButton.disabled = true;
    startButton.innerText = "Searching...";
    socket.emit('find_partner');
});

nextButton.addEventListener('click', () => {
    hangUp();
    statusText.innerText = "جاري البحث عن شخص جديد...";
    remoteVideo.srcObject = null;
    clearChat();

    // 👇 انسخ نفس منطق جمع البيانات من زر Start ضعه هنا أيضاً
    const genderFilter = document.querySelector('input[name="gender"]:checked').value;
    const ageFilter = document.getElementById('AgeRange').value; // تأكد من ID السلايدر
    const vipStatus = document.getElementById('vipStatusInput').value === "1"; // قراءة من الحقل المخفي

    const userData = {
        gender: genderFilter,
        age: ageFilter,
        is_vip: vipStatus
    };
    
    // إرسال طلب البحث مع البيانات
    socket.emit('find_partner', userData);
});

// 3. استقبال أحداث Socket.IO
socket.on('waiting', () => {
    console.log("Waiting for a partner...");
});

socket.on('match_found', (data) => {
    console.log("Match found!", data);
    currentRoom = data.room;
    isInitiator = (data.role === 'initiator');
    startButton.style.display = 'none'; // إخفاء زر البدء
    
    // انضمام فعلي للغرفة من جهة العميل لضمان وصول الرسائل
    socket.emit('join_specific_room', { room: currentRoom });

    startWebRTC();
});

socket.on('signal', async (data) => {
    if (!peerConnection) return;

    if (data.type === 'offer') {
        await peerConnection.setRemoteDescription(new RTCSessionDescription(data.sdp));
        const answer = await peerConnection.createAnswer();
        await peerConnection.setLocalDescription(answer);
        socket.emit('signal', { room: currentRoom, type: 'answer', sdp: answer });
    } 
    else if (data.type === 'answer') {
        await peerConnection.setRemoteDescription(new RTCSessionDescription(data.sdp));
    } 
    else if (data.type === 'candidate') {
        try {
            await peerConnection.addIceCandidate(new RTCIceCandidate(data.candidate));
        } catch (e) {
            console.error('Error adding received ice candidate', e);
        }
    }
});

socket.on('peer_disconnected', () => {
    console.log("Partner disconnected"); // للمطور فقط في الكونسول
    
    // 1. تحديث نص الحالة بدلاً من إظهار نافذة مزعجة
    if (statusText) {
        statusText.innerText = "الشريك غادر. اضغط Next للبحث عن شخص جديد.";
        statusText.style.color = "red"; // (اختياري) تغيير اللون للأحمر للتنبيه
    }

    // 2. إيقاف الاتصال وتنظيف الفيديو
    hangUp();
    remoteVideo.srcObject = null; // إزالة صورة الشريك
    
    // 3. إعادة تفعيل أزرار التحكم (إذا لزم الأمر)
    // مثلاً، نتأكد أن زر Next مفعل
    nextButton.disabled = false;
    
    // ملاحظة: لا نوقف الكاميرا المحلية (localVideo) لنبقي المستخدم جاهزاً
});

// 4. منطق WebRTC
function startWebRTC() {
    peerConnection = new RTCPeerConnection(rtcConfig);

    // إضافة المسار المحلي للاتصال
    localStream.getTracks().forEach(track => {
        peerConnection.addTrack(track, localStream);
    });

    // عند استقبال فيديو من الطرف الآخر
    peerConnection.ontrack = (event) => {
        remoteVideo.srcObject = event.streams[0];
    };

    // عند العثور على مرشح ICE (طريق للاتصال)
    peerConnection.onicecandidate = (event) => {
        if (event.candidate) {
            socket.emit('signal', {
                room: currentRoom,
                type: 'candidate',
                candidate: event.candidate
            });
        }
    };

    // إذا كنت أنت "المبادر"، ابدأ بإرسال العرض (Offer)
    if (isInitiator) {
        createOffer();
    }
}

async function createOffer() {
    try {
        const offer = await peerConnection.createOffer();
        await peerConnection.setLocalDescription(offer);
        socket.emit('signal', { room: currentRoom, type: 'offer', sdp: offer });
    } catch (err) {
        console.error(err);
    }
}

function hangUp() {
    if (peerConnection) {
        peerConnection.close();
        peerConnection = null;
    }
    if (currentRoom) {
        socket.emit('leave_chat', { room: currentRoom });
        currentRoom = null;
    }
} 

// --- عناصر الشات ---
const chatMessages = document.getElementById('chatMessages'); // تأكد أن هذا الـ ID موجود في HTML
const msgInput = document.getElementById('msgInput');
const sendBtn = document.getElementById('sendBtn');

// 1. تفعيل/تعطيل الشات
function enableChat(enable) {
    msgInput.disabled = !enable;
    sendBtn.disabled = !enable;
    if(enable) msgInput.focus();
}

// 2. إرسال الرسالة
function sendMessage() {
    const msg = msgInput.value;
    if (msg.trim() !== "" && currentRoom) {
        // إرسال للسيرفر
        socket.emit('send_message', { room: currentRoom, message: msg });
        msgInput.value = ""; // تفريغ الخانة
    }
}

// ربط الأزرار
sendBtn.addEventListener('click', sendMessage);
msgInput.addEventListener('keypress', (e) => {
    if (e.key === 'Enter') sendMessage();
});

// 3. استقبال الرسالة وعرضها
socket.on('receive_message', (data) => {
    // هل أنا المرسل؟
    const isMe = (data.sender_sid === socket.id);
    appendMessage(data.msg, isMe, data.sender_name);
});

// دالة بناء شكل الرسالة
function appendMessage(msg, isMe, senderName) {
    const msgDiv = document.createElement('div');
    msgDiv.classList.add('message-bubble');
    
    if (isMe) {
        msgDiv.classList.add('my-msg');
        msgDiv.textContent = msg; // رسالتي لا تحتاج لاسمي
    } else {
        msgDiv.classList.add('partner-msg');
        // عرض اسم الشريك فوق الرسالة
        msgDiv.innerHTML = `<small style="display:block; font-size:10px; opacity:0.7; margin-bottom:2px;">${senderName}</small>` + msg;
    }
    
    chatMessages.appendChild(msgDiv);
    // النزول لأسفل الشات تلقائياً
    chatMessages.scrollTop = chatMessages.scrollHeight;
}

// تنظيف الشات عند البحث عن شخص جديد (مهم جداً)
function clearChat() {
    chatMessages.innerHTML = ''; 
    // إضافة رسالة ترحيبية
    const sysMsg = document.createElement('div');
    sysMsg.className = 'system-msg';
    sysMsg.innerText = "بداية المحادثة المشفرة...";
    chatMessages.appendChild(sysMsg);
}