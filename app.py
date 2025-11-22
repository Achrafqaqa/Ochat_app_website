from flask import Flask, render_template, request, jsonify, session, redirect, url_for
from flask_socketio import SocketIO, emit, join_room, leave_room
from flask_sqlalchemy import SQLAlchemy
import os
import uuid  

app = Flask(__name__)
app.config['SECRET_KEY'] = 'secret!'

# --- 1. إعدادات قاعدة البيانات ---
basedir = os.path.abspath(os.path.dirname(__file__))
app.config['SQLALCHEMY_DATABASE_URI'] = 'sqlite:///' + os.path.join(basedir, 'chat.db')
app.config['SQLALCHEMY_TRACK_MODIFICATIONS'] = False

db = SQLAlchemy(app)
socketio = SocketIO(app, cors_allowed_origins="*")

# --- 2. تصميم الجدول (Model) ---
class User(db.Model):
    id = db.Column(db.Integer, primary_key=True)
    uid = db.Column(db.String(36), unique=True)  # 👈 البصمة الثابتة (UUID)
    session_id = db.Column(db.String(100), nullable=False) # الـ SID (متغير)
    
    nickname = db.Column(db.String(50))
    country = db.Column(db.String(50))
    age = db.Column(db.Integer)
    gender = db.Column(db.String(10))
    is_vip = db.Column(db.Boolean, default=False)

    def __repr__(self):
        return f'<User {self.nickname}>'

# --- 3. إنشاء/تحديث قاعدة البيانات ---
with app.app_context():
    # ⚠️ هام جداً: إذا ظهرت مشاكل "Column not found"، أزل علامة # من السطر التالي وشغل السيرفر مرة واحدة
    # db.drop_all()  
    db.create_all()
    print("♻️ Database checked/created successfully!")

# قائمة الانتظار (في الذاكرة)
waiting_users = []
user_preferences = {}

# --- 4. المسارات (Routes) ---

@app.route('/', methods=['GET', 'POST'])
def landing():
    if request.method == 'POST':
        # هل المستخدم لديه بصمة سابقة؟
        user_uid = session.get('user_uid')
        
        # إذا لم يكن لديه، نولد واحدة جديدة
        if not user_uid:
            user_uid = str(uuid.uuid4())
        
        # حفظ البيانات في الجلسة
        session['user_data'] = {
            'uid': user_uid,  # 👈 حفظنا البصمة
            'nickname': request.form.get('nickname'),
            'country': request.form.get('country'),
            'age': request.form.get('age'),
            'gender': request.form.get('gender'),
            'is_vip': request.form.get('is_vip') == '1'
        }
        # حفظ البصمة في الكوكيز بشكل دائم
        session['user_uid'] = user_uid
        
        return redirect(url_for('chat'))

    return render_template('Landing.html')

@app.route('/chat')
def chat():
    # الحماية: منع الدخول المباشر بدون بيانات
    if 'user_data' not in session:
        return redirect(url_for('landing'))
    
    return render_template('index.html', user=session['user_data'])

# --- 5. منطق Socket.IO ---

@socketio.on('connect')
def handle_connect(auth=None):
    user_data = session.get('user_data')
    print(f"--- 🔌 Connecting... ---")

    if user_data:
        uid = user_data.get('uid')
        
        # 🔍 البحث في القاعدة باستخدام البصمة الثابتة (UID)
        existing_user = User.query.filter_by(uid=uid).first()
        
        if existing_user:
            # ✅ المستخدم موجود سابقاً: فقط نحدث الـ SID الجديد
            print(f"👋 Welcome back {existing_user.nickname}! Updating SID.")
            existing_user.session_id = request.sid # تحديث معرف الاتصال
            
            # تحديث المعلومات الأخرى في حال غيرها في صفحة الهبوط
            existing_user.nickname = user_data.get('nickname')
            existing_user.is_vip = user_data.get('is_vip')
            
            db.session.commit()
            
        else:
            # 🆕 مستخدم جديد كلياً
            print(f"➕ Creating NEW User: {user_data.get('nickname')}")
            new_user = User(
                uid=uid,  # تخزين البصمة
                session_id=request.sid,
                nickname=user_data.get('nickname'),
                country=user_data.get('country'),
                age=user_data.get('age'),
                gender=user_data.get('gender'),
                is_vip=user_data.get('is_vip', False)
            )
            db.session.add(new_user)
            db.session.commit()
    else:
        print("⚠️ Guest connected (No Data).")

@socketio.on('disconnect')
def handle_disconnect():
    if request.sid in waiting_users:
        waiting_users.remove(request.sid)
    
    # 👈 أضف هذا السطر لحذف التفضيلات عند الخروج
    if request.sid in user_preferences:
        del user_preferences[request.sid]
    
    emit('peer_disconnected', room=request.sid, broadcast=True, include_self=False)
    print(f"❌ User disconnected: {request.sid}")
    
@socketio.on('find_partner')
def find_partner(data=None):
    sender_sid = request.sid
    
    # 1. جلب بياناتي من قاعدة البيانات
    current_user = User.query.filter_by(session_id=sender_sid).first()
    if not current_user: return

    # 2. تحديد ماذا أريد (Filtering Logic)
    # الافتراضي: أبحث عن أي شخص (Any)
    target_gender = 'any'
    
    # إذا كنت VIP وأرسلت تفضيلات، سأحترمها
    if current_user.is_vip and data:
        target_gender = data.get('gender', 'any')
        print(f"👑 VIP {current_user.nickname} filtering for: {target_gender}")
    
    # 3. تسجيل رغبتي في الذاكرة
    user_preferences[sender_sid] = {
        'gender': target_gender
    }

    # 4. البحث عن شريك مناسب (Matching Algorithm)
    partner_found_sid = None
    
    for potential_sid in waiting_users:
        # لا تربطني بنفسي
        if potential_sid == sender_sid: continue
        
        # جلب بيانات الشخص المنتظر
        potential_user = User.query.filter_by(session_id=potential_sid).first()
        if not potential_user: continue
        
        # جلب رغبات الشخص المنتظر
        potential_prefs = user_preferences.get(potential_sid, {'gender': 'any'})
        
        # --- 🧠 شرط التوافق المتبادل ---
        
        # أ) هل هو يطابق طلبي؟ (أبحث عن الكل OR جنسه هو ما أريد)
        match_my_wish = (target_gender == 'any') or (target_gender == potential_user.gender)
        
        # ب) هل أنا أطابق طلبه؟ (يبحث عن الكل OR جنسي هو ما يريد)
        match_their_wish = (potential_prefs['gender'] == 'any') or (potential_prefs['gender'] == current_user.gender)
        
        if match_my_wish and match_their_wish:
            partner_found_sid = potential_sid
            break # وجدنا الشريك!
            
    if partner_found_sid:
        # --- تم العثور على شريك ---
        
        # إزالة الشريك من الانتظار وحذف التفضيلات
        waiting_users.remove(partner_found_sid)
        user_preferences.pop(partner_found_sid, None)
        user_preferences.pop(sender_sid, None)
        
        # إنشاء الغرفة
        room_id = f"{sender_sid}-{partner_found_sid}"
        join_room(room_id, sid=sender_sid)
        join_room(room_id, sid=partner_found_sid)
        
        # جلب بيانات الشريك من القاعدة
        partner_user = User.query.filter_by(session_id=partner_found_sid).first()
        
        # بياناتي (للشريك)
        my_info = {
            'partnerName': current_user.nickname,
            'partnerCountry': current_user.country
        }
        # بيانات الشريك (لي)
        partner_info = {
            'partnerName': partner_user.nickname,
            'partnerCountry': partner_user.country
        }

        emit('match_found', {'room': room_id, 'role': 'initiator', **partner_info}, room=sender_sid)
        emit('match_found', {'room': room_id, 'role': 'receiver', **my_info}, room=partner_found_sid)
        
        print(f"✅ MATCHED: {current_user.nickname} ({current_user.gender}) <--> {partner_user.nickname} ({partner_user.gender})")

    else:
        # --- لم نجد أحداً ---
        if sender_sid not in waiting_users:
            waiting_users.append(sender_sid)
        
        msg = f"Looking for {target_gender}..." if target_gender != 'any' else "Looking for anyone..."
        emit('waiting', {'message': msg})

@socketio.on('join_specific_room')
def handle_join_room(data):
    join_room(data['room'])

@socketio.on('signal')
def handle_signal(data):
    room = data['room']
    emit('signal', data, room=room, include_self=False)

@socketio.on('send_message')
def handle_message(data):
    room = data.get('room')
    msg = data.get('message')
    
    if room and msg:
        # 1. جلب اسم المرسل من قاعدة البيانات
        sender = User.query.filter_by(session_id=request.sid).first()
        sender_name = sender.nickname if sender else "Stranger"
        
        # 2. إرسال الرسالة للغرفة (بما في ذلك المرسل نفسه ليراها)
        # نرسل sid لنعرف في الجافاسكريبت هل هذه رسالتي أم رسالة غيري
        emit('receive_message', {
            'msg': msg, 
            'sender_sid': request.sid, 
            'sender_name': sender_name
        }, room=room)
        
@socketio.on('leave_chat')
def leave_chat(data):
    room = data.get('room')
    if room:
        leave_room(room)
        emit('peer_disconnected', room=room, include_self=False)

# --- 6. محاكاة الدفع ---
@app.route('/confirm_payment_mock', methods=['POST'])
def confirm_payment():
    data = request.json
    sid = data.get('sid')
    
    user = User.query.filter_by(session_id=sid).first()
    if user:
        user.is_vip = True
        db.session.commit()
        return jsonify({"status": "success", "message": "User is now VIP!"})
    return jsonify({"status": "error", "message": "User not found"}), 404

if __name__ == '__main__':
    socketio.run(app, debug=True, allow_unsafe_werkzeug=True) 