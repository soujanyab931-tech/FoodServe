import streamlit as st
import json
import hashlib
import secrets
import hmac
import os
import urllib.request
import urllib.error
import io
import zipfile

from pathlib import Path
from datetime import datetime


# =====================================================
# PAGE CONFIGURATION
# =====================================================

st.set_page_config(
    page_title="DBIT Canteen",
    page_icon="🍽️",
    layout="wide"
)


# =====================================================
# AESTHETIC WEBSITE DESIGN
# =====================================================

st.markdown("""
<style>

.stApp {
    background: linear-gradient(
        135deg,
        #fffaf0,
        #f1f7ef,
        #fff3e6
    );
    color: #263b2d;
}

h1, h2, h3 {
    color: #174b35 !important;
    font-weight: 750 !important;
}

.stButton > button,
.stFormSubmitButton > button {
    background: linear-gradient(
        90deg,
        #1f6848,
        #36865c
    );
    color: white !important;
    border: none;
    border-radius: 12px;
    padding: 10px 18px;
    font-weight: bold;
}

.stButton > button:hover,
.stFormSubmitButton > button:hover {
    background: #174b35;
    color: white !important;
    border: none;
}

[data-testid="stVerticalBlockBorderWrapper"] {
    background: rgba(255,255,255,0.85);
    border: 1px solid #e2eadf;
    border-radius: 16px;
    box-shadow: 0 4px 15px rgba(35,68,47,0.06);
}

[data-testid="stMetric"] {
    background: white;
    padding: 15px;
    border-radius: 14px;
    border: 1px solid #e2eadf;
}

[data-testid="stSidebar"] {
    background: #edf4eb;
}

input {
    border-radius: 10px !important;
}

hr {
    border-color: #dce7d9;
}

</style>
""", unsafe_allow_html=True)


# =====================================================
# FILE STORAGE
# =====================================================

BASE_DIR = Path(__file__).parent

DATA_DIR = BASE_DIR / "data"
RECEIPT_DIR = BASE_DIR / "receipts"

DATA_DIR.mkdir(exist_ok=True)
RECEIPT_DIR.mkdir(exist_ok=True)

USER_FILE = DATA_DIR / "users.json"
ORDER_FILE = DATA_DIR / "orders.json"
NOTIFICATION_FILE = DATA_DIR / "notifications.json"
FOOD_AVAILABILITY_FILE = DATA_DIR / "food_availability.json"


def load_data(file):

    if not file.exists():
        return []

    try:
        content = file.read_text(encoding="utf-8").strip()

        if not content:
            return []

        result = json.loads(content)

        return result if isinstance(result, list) else []

    except (json.JSONDecodeError, OSError):
        return []


def save_data(file, data):

    file.write_text(
        json.dumps(data, indent=4),
        encoding="utf-8"
    )


# =====================================================
# PASSWORD SECURITY
# =====================================================

def hash_password(password, salt=None):

    if salt is None:
        salt = secrets.token_hex(16)

    hashed = hashlib.pbkdf2_hmac(
        "sha256",
        password.encode(),
        salt.encode(),
        200000
    ).hex()

    return salt, hashed


def verify_password(password, salt, saved_hash):

    _, entered_hash = hash_password(password, salt)

    return hmac.compare_digest(entered_hash, saved_hash)


# =====================================================
# DEFAULT ADMIN AND STAFF ACCOUNTS
# =====================================================

def create_default_accounts():

    users = load_data(USER_FILE)

    accounts = [
        {
            "name": "DBIT Admin",
            "email": "admin@dbit.com",
            "password": "admin123",
            "role": "admin"
        },
        {
            "name": "Canteen Staff",
            "email": "staff@dbit.com",
            "password": "staff123",
            "role": "staff"
        }
    ]

    for account in accounts:

        existing = any(
            u.get("email") == account["email"]
            for u in users
        )

        if not existing:

            salt, password_hash = hash_password(
                account["password"]
            )

            users.append({
                "name": account["name"],
                "email": account["email"],
                "salt": salt,
                "password_hash": password_hash,
                "role": account["role"]
            })

    save_data(USER_FILE, users)


create_default_accounts()


# =====================================================
# PHONE NUMBER VALIDATION
# =====================================================

def normalize_indian_phone(phone):

    digits = "".join(
        ch for ch in str(phone)
        if ch.isdigit()
    )

    if len(digits) == 10:
        return "+91" + digits

    if len(digits) == 12 and digits.startswith("91"):
        return "+" + digits

    if len(digits) == 11 and digits.startswith("0"):
        return "+91" + digits[1:]

    return None


def get_customer_phone(email):

    users = load_data(USER_FILE)

    user = next(
        (u for u in users if u.get("email") == email),
        None
    )

    if user:
        return user.get("phone", "")

    return ""


# =====================================================
# WHATSAPP CLOUD API SETTINGS
# =====================================================

def get_whatsapp_setting(key, default=""):

    try:
        value = st.secrets.get(key, None)

        if value:
            return str(value).strip()

    except Exception:
        pass

    return os.getenv(key, default).strip()

def send_whatsapp_ready_message(order):

    access_token = get_whatsapp_setting(
        "WHATSAPP_ACCESS_TOKEN"
    )

    phone_number_id = get_whatsapp_setting(
        "WHATSAPP_PHONE_NUMBER_ID"
    )

    template_name = get_whatsapp_setting(
        "WHATSAPP_TEMPLATE_NAME",
        "order_ready"
    )

    api_version = get_whatsapp_setting(
        "WHATSAPP_API_VERSION",
        "v22.0"
    )

    if not access_token or not phone_number_id:

        return False, (
            "WhatsApp API credentials are not configured."
        )

    phone = order.get("phone", "")

    if not phone:
        phone = get_customer_phone(order.get("email", ""))

    phone = normalize_indian_phone(phone)

    if not phone:

        return False, (
            "Customer mobile number is missing or invalid."
        )

    recipient = phone.replace("+", "")

    url = (
        f"https://graph.facebook.com/"
        f"{api_version}/{phone_number_id}/messages"
    )

    payload = {
        "messaging_product": "whatsapp",
        "to": recipient,
        "type": "template",
        "template": {
            "name": template_name,
            "language": {
                "code": "en_US"
            },
            "components": [
                {
                    "type": "body",
                    "parameters": [
                        {
                            "type": "text",
                            "text": order.get("token", "")
                        }
                    ]
                }
            ]
        }
    }

    request = urllib.request.Request(
        url,
        data=json.dumps(payload).encode("utf-8"),
        headers={
            "Authorization": f"Bearer {access_token}",
            "Content-Type": "application/json"
        },
        method="POST"
    )

    try:

        with urllib.request.urlopen(
            request,
            timeout=20
        ) as response:

            result = json.loads(
                response.read().decode("utf-8")
            )

            if result.get("messages"):

                return True, (
                    "WhatsApp message accepted by Meta."
                )

            return False, (
                "WhatsApp message was not confirmed."
            )

    except urllib.error.HTTPError as error:

        details = error.read().decode(
            "utf-8",
            errors="replace"
        )

        return False, (
            f"WhatsApp API error {error.code}: "
            f"{details[:300]}"
        )

    except Exception as error:

        return False, (
            f"WhatsApp sending failed: {error}"
        )


# =====================================================
# FOOD MENU
# =====================================================

MENU = [

    {"id": 1, "name": "Sandwich", "price": 40,
     "category": "Snacks", "emoji": "🥪"},

    {"id": 2, "name": "Burger", "price": 70,
     "category": "Snacks", "emoji": "🍔"},

    {"id": 3, "name": "French Fries", "price": 60,
     "category": "Snacks", "emoji": "🍟"},

    {"id": 4, "name": "Veg Noodles", "price": 70,
     "category": "Meals", "emoji": "🍜"},

    {"id": 5, "name": "Egg Noodles", "price": 80,
     "category": "Meals", "emoji": "🍜"},

    {"id": 6, "name": "Veg Fried Rice", "price": 80,
     "category": "Meals", "emoji": "🍚"},

    {"id": 7, "name": "Egg Fried Rice", "price": 90,
     "category": "Meals", "emoji": "🍛"},

    {"id": 8, "name": "Samosa", "price": 20,
     "category": "Snacks", "emoji": "🥟"},

    {"id": 9, "name": "Vada Pav", "price": 30,
     "category": "Snacks", "emoji": "🍔"},

    {"id": 10, "name": "Tea", "price": 20,
     "category": "Drinks", "emoji": "☕"},

    {"id": 11, "name": "Coffee", "price": 30,
     "category": "Drinks", "emoji": "☕"},

    {"id": 12, "name": "Ice Cream", "price": 40,
     "category": "Desserts", "emoji": "🍨"},

    {"id": 13, "name": "Lays Chips", "price": 20,
     "category": "Snacks", "emoji": "🥔"},

    {"id": 14, "name": "Parle-G", "price": 10,
     "category": "Snacks", "emoji": "🍪"},

    {"id": 15, "name": "Good Day", "price": 20,
     "category": "Snacks", "emoji": "🍪"},

    {"id": 16, "name": "Oreo", "price": 20,
     "category": "Snacks", "emoji": "🍪"},

    {"id": 17, "name": "Marie Gold", "price": 20,
     "category": "Snacks", "emoji": "🍪"},

    {"id": 18, "name": "Hide & Seek", "price": 40,
     "category": "Snacks", "emoji": "🍪"},

    {"id": 19, "name": "KrackJack", "price": 20,
     "category": "Snacks", "emoji": "🍪"},

    {"id": 20, "name": "Cadbury Dairy Milk ₹10", "price": 10,
     "category": "Chocolates", "emoji": "🍫"},

    {"id": 21, "name": "Cadbury Dairy Milk ₹20", "price": 20,
     "category": "Chocolates", "emoji": "🍫"},

    {"id": 22, "name": "Cadbury Dairy Milk ₹40", "price": 40,
     "category": "Chocolates", "emoji": "🍫"},

    {"id": 23, "name": "Cadbury Dairy Milk ₹100", "price": 100,
     "category": "Chocolates", "emoji": "🍫"},

    {"id": 24, "name": "KitKat", "price": 20,
     "category": "Chocolates", "emoji": "🍫"},

    {"id": 25, "name": "5 Star", "price": 20,
     "category": "Chocolates", "emoji": "🍫"},

    {"id": 26, "name": "Bingo!", "price": 20,
     "category": "Snacks", "emoji": "🥔"},

    {"id": 27, "name": "Uncle Chips", "price": 20,
     "category": "Snacks", "emoji": "🥔"}

]


# =====================================================
# FOOD AVAILABILITY MANAGEMENT
# =====================================================

def load_food_availability():

    default_values = {
        str(item["id"]): True
        for item in MENU
    }

    if not FOOD_AVAILABILITY_FILE.exists():

        save_food_availability(default_values)
        return default_values

    try:

        content = FOOD_AVAILABILITY_FILE.read_text(
            encoding="utf-8"
        ).strip()

        saved_values = json.loads(content) if content else {}

        if not isinstance(saved_values, dict):
            saved_values = {}

        for item_id, default_value in default_values.items():

            saved_values.setdefault(
                item_id,
                default_value
            )

        return {
            key: bool(value)
            for key, value in saved_values.items()
        }

    except (json.JSONDecodeError, OSError):

        return default_values


def save_food_availability(availability):

    FOOD_AVAILABILITY_FILE.write_text(
        json.dumps(availability, indent=4),
        encoding="utf-8"
    )


def food_is_available(food_id):

    availability = load_food_availability()

    return availability.get(
        str(food_id),
        True
    )
# =====================================================
# SESSION STATE
# =====================================================

existing_users = load_data(USER_FILE)

has_customer = any(
    u.get("role") == "customer"
    for u in existing_users
)

defaults = {
    "page": "login" if has_customer else "register",
    "user": None,
    "cart": [],
    "checkout_method": "UPI",
    "payment_order": None
}

for key, value in defaults.items():

    if key not in st.session_state:
        st.session_state[key] = value


def navigate(page):

    st.session_state.page = page
    st.rerun()


# =====================================================
# CART FUNCTIONS
# =====================================================

def add_to_cart(item):

    if not food_is_available(item["id"]):
        st.warning(f"{item['name']} is currently unavailable.")
        return

    for cart_item in st.session_state.cart:

        if cart_item["id"] == item["id"]:

            cart_item["quantity"] += 1
            return

    st.session_state.cart.append({
        **item,
        "quantity": 1
    })


def cart_total():

    return sum(
        item["price"] * item["quantity"]
        for item in st.session_state.cart
    )


def cart_count():

    return sum(
        item["quantity"]
        for item in st.session_state.cart
    )


# =====================================================
# RECEIPT GENERATION
# =====================================================

def generate_receipt(order):

    lines = [
        "================================",
        "          DBIT CANTEEN",
        "       DIGITAL RECEIPT",
        "================================",
        f"Token Number: {order['token']}",
        f"Customer: {order['customer']}",
        f"Email: {order['email']}",
        f"Date: {order['date']}",
        "--------------------------------",
        "ITEMS"
    ]

    for item in order["items"]:

        amount = item["price"] * item["quantity"]

        lines.append(
            f"{item['name']} x {item['quantity']} = Rs.{amount}"
        )

    lines.extend([
        "--------------------------------",
        f"TOTAL: Rs.{order['total']}",
        f"Payment: {order['payment_method']}",
        f"Payment Status: {order['payment_status']}",
        "--------------------------------",
        "Thank you for ordering!",
        "Please collect your food",
        "using your token number.",
        "================================"
    ])

    return "\n".join(lines)


# =====================================================
# WEBSITE NOTIFICATIONS
# =====================================================

def send_notification(order, message):

    notifications = load_data(NOTIFICATION_FILE)

    notifications.append({

        "token": order["token"],
        "email": order["email"],
        "message": message,
        "date": datetime.now().strftime(
            "%d-%m-%Y %I:%M %p"
        ),
        "read": False

    })

    save_data(NOTIFICATION_FILE, notifications)


# =====================================================
# REGISTER PAGE
# =====================================================

def register_page():

    st.title("🍽️ DBIT CANTEEN")

    st.subheader("Create Your Account")

    st.write(
        "Register now and enjoy a faster canteen experience."
    )

    with st.form("register"):

        name = st.text_input("Full Name")

        email = st.text_input("Email")

        phone_input = st.text_input(
            "Mobile Number",
            placeholder="Enter your 10-digit mobile number"
        )

        password = st.text_input(
            "Password",
            type="password"
        )

        confirm = st.text_input(
            "Confirm Password",
            type="password"
        )

        submit = st.form_submit_button(
            "CREATE ACCOUNT",
            use_container_width=True
        )

    if submit:

        name = name.strip()
        email = email.strip().lower()
        phone = normalize_indian_phone(phone_input)

        users = load_data(USER_FILE)

        if not all([
            name,
            email,
            phone_input,
            password,
            confirm
        ]):

            st.error("Please fill all fields.")

        elif "@" not in email or "." not in email:

            st.error("Enter a valid email.")

        elif phone is None:

            st.error(
                "Enter a valid 10-digit Indian mobile number."
            )

        elif len(password) < 6:

            st.error(
                "Password must contain at least 6 characters."
            )

        elif password != confirm:

            st.error("Passwords do not match.")

        elif any(
            u.get("email") == email
            for u in users
        ):

            st.error("Email already registered.")

        else:

            salt, password_hash = hash_password(password)

            users.append({

                "name": name,
                "email": email,
                "phone": phone,
                "salt": salt,
                "password_hash": password_hash,
                "role": "customer"

            })

            save_data(USER_FILE, users)

            st.success(
                "Registration successful! Please login."
            )

            navigate("login")

    if st.button(
        "Already Registered? Login",
        use_container_width=True
    ):

        navigate("login")


# =====================================================
# LOGIN PAGE
# =====================================================

def login_page():

    st.title("🍽️ DBIT CANTEEN")

    st.subheader("Welcome Back!")

    st.write("Login to continue.")

    role = st.selectbox(
        "Login As",
        ["Customer", "Admin", "Canteen Staff"]
    )

    with st.form("login"):

        email = st.text_input("Email")

        password = st.text_input(
            "Password",
            type="password"
        )

        submit = st.form_submit_button(
            "LOGIN",
            use_container_width=True
        )

    if submit:

        email = email.strip().lower()

        users = load_data(USER_FILE)

        user = next(
            (
                u for u in users
                if u.get("email") == email
            ),
            None
        )

        expected_role = {
            "Customer": "customer",
            "Admin": "admin",
            "Canteen Staff": "staff"
        }[role]

        if (
            user
            and user.get("role") == expected_role
            and verify_password(
                password,
                user["salt"],
                user["password_hash"]
            )
        ):

            st.session_state.user = user

            if expected_role == "customer":
                navigate("home")

            elif expected_role == "admin":
                navigate("admin")

            else:
                navigate("staff")

        else:

            st.error("Invalid login details.")

    if st.button(
        "Create New Customer Account",
        use_container_width=True
    ):

        navigate("register")
        # =====================================================
# CUSTOMER HOME PAGE
# =====================================================

def home_page():

    user = st.session_state.user

    st.title("🍽️ DBIT CANTEEN")

    st.divider()

    st.title(f"Welcome, {user['name']}!")

    st.subheader("Good Food • Less Waiting")

    st.write(
        "Order your favourite food online "
        "and collect it from our college canteen."
    )

    # Existing customers can add a mobile number.
    if user.get("role") == "customer" and not user.get("phone"):

        st.warning(
            "Add your mobile number to receive WhatsApp updates."
        )

        with st.form("add_mobile"):

            phone_input = st.text_input(
                "Mobile Number",
                placeholder="Enter your 10-digit mobile number"
            )

            save_phone = st.form_submit_button(
                "SAVE MOBILE NUMBER"
            )

        if save_phone:

            phone = normalize_indian_phone(phone_input)

            if phone is None:

                st.error("Enter a valid mobile number.")

            else:

                users = load_data(USER_FILE)

                for saved_user in users:

                    if saved_user.get("email") == user["email"]:

                        saved_user["phone"] = phone

                save_data(USER_FILE, users)

                st.session_state.user["phone"] = phone

                st.success("Mobile number saved!")

                st.rerun()

    col1, col2 = st.columns(2)

    with col1:

        if st.button(
            "🍔 VIEW MENU",
            use_container_width=True
        ):

            navigate("menu")

    with col2:

        if st.button(
            f"🛒 CART ({cart_count()})",
            use_container_width=True
        ):

            navigate("cart")

    st.divider()

    col1, col2 = st.columns(2)

    with col1:

        if st.button("📦 MY ORDER HISTORY"):

            navigate("history")

    with col2:

        if st.button("🔔 NOTIFICATIONS"):

            navigate("notifications")

    if st.button("LOGOUT"):

        st.session_state.user = None
        st.session_state.cart = []

        navigate("login")


# =====================================================
# FOOD MENU PAGE
# =====================================================

def menu_page():

    st.title("🍴 FOOD MENU")
    st.write("Choose your favourite food.")

    categories = ["All"] + sorted(
        set(item["category"] for item in MENU)
    )

    category = st.selectbox("Select Category", categories)

    search = st.text_input(
        "Search food",
        placeholder="Enter food name..."
    )

    items = [
        item for item in MENU
        if (
            category == "All"
            or item["category"] == category
        )
        and search.strip().lower() in item["name"].lower()
    ]

    if not items:
        st.info("No food items match your search.")

    for start in range(0, len(items), 3):

        columns = st.columns(3)

        for col, item in zip(columns, items[start:start + 3]):

            with col:

                with st.container(border=True):

                    st.markdown(
                        f"<h1 style='text-align:center'>{item['emoji']}</h1>",
                        unsafe_allow_html=True
                    )

                    st.subheader(item["name"])

                    st.write(f"**₹{item['price']}**")

                    if food_is_available(item["id"]):

                        if st.button(
                            "ADD TO CART",
                            key=f"add_{item['id']}",
                            use_container_width=True
                        ):

                            add_to_cart(item)
                            st.success("Added to cart!")

                    else:

                        st.error("Currently Unavailable")

    st.divider()

    if st.button("🛒 GO TO CART"):
        navigate("cart")

    if st.button("HOME"):
        navigate("home")


# =====================================================
# CART PAGE
# =====================================================

def cart_page():

    st.title("🛒 YOUR CART")

    cart = st.session_state.cart

    if not cart:

        st.info("Your cart is empty.")

    else:

        for item in cart:

            col1, col2, col3 = st.columns(3)

            col1.write(item["name"])

            col2.write(
                f"₹{item['price']} x {item['quantity']}"
            )

            col3.write(
                f"₹{item['price'] * item['quantity']}"
            )

        st.divider()

        st.subheader(
            f"Total: ₹{cart_total()}"
        )

        if st.button("PROCEED TO PAYMENT"):

            navigate("payment")

    if st.button("CONTINUE SHOPPING"):

        navigate("menu")


# =====================================================
# PAYMENT PAGE
# =====================================================

def payment_page():

    st.title("💳 CHECKOUT & PAYMENT")

    if not st.session_state.cart:

        st.warning("Your cart is empty.")

        if st.button("GO TO MENU"):
            navigate("menu")

        return

    st.subheader("Order Summary")

    for item in st.session_state.cart:

        st.write(
            f"{item['name']} x {item['quantity']} "
            f"= ₹{item['price'] * item['quantity']}"
        )

    total = cart_total()

    st.divider()

    st.subheader(
        f"Total Amount: ₹{total}"
    )

    method = st.radio(
        "Select Payment Method",
        ["UPI (Demo)", "Card (Demo)"]
    )

    st.warning(
        "DEMO PAYMENT ONLY. "
        "No real money will be transferred."
    )

    if st.button(
        "PAY NOW",
        use_container_width=True
    ):

        unavailable_items = [
            item["name"] for item in st.session_state.cart
            if not food_is_available(item["id"])
        ]

        if unavailable_items:

            st.error(
                "These items are now unavailable: "
                + ", ".join(unavailable_items)
                + ". Please return to the menu and update your cart."
            )

            return

        orders = load_data(ORDER_FILE)

        # Generate a token based on the highest existing token.
        token_numbers = []

        for saved_order in orders:

            token = saved_order.get("token", "")

            if token.startswith("DBIT"):

                try:

                    token_numbers.append(
                        int(token[4:])
                    )

                except ValueError:
                    pass

        next_number = (
            max(token_numbers) + 1
            if token_numbers
            else 1
        )

        token = f"DBIT{next_number:04d}"

        now = datetime.now().strftime(
            "%d-%m-%Y %I:%M %p"
        )

        order = {

            "token": token,

            "customer": st.session_state.user["name"],

            "email": st.session_state.user["email"],

            "phone": st.session_state.user.get("phone", ""),

            "items": st.session_state.cart.copy(),

            "total": total,

            "payment_method": method,

            "payment_status": "Successful (Demo)",

            "date": now,

            "status": "Pending",

            "notification_sent": False,

            "whatsapp_sent": False,

            "whatsapp_status": "Not sent yet"

        }

        orders.append(order)

        save_data(ORDER_FILE, orders)

        st.session_state.payment_order = order

        st.session_state.cart = []

        navigate("receipt")
        # =====================================================
# RECEIPT PAGE
# =====================================================

def receipt_page():

    order = st.session_state.payment_order

    if order is None:

        st.warning("No recent payment receipt found.")

        if st.button("GO HOME"):
            navigate("home")

        return

    st.title("✅ PAYMENT SUCCESSFUL!")

    st.success("Your order has been placed.")

    st.subheader(
        f"Your Token Number: {order['token']}"
    )

    receipt = generate_receipt(order)

    st.text(receipt)

    st.download_button(
        "DOWNLOAD RECEIPT",
        receipt,
        file_name=f"{order['token']}_receipt.txt"
    )

    st.info(
        "Your order has been sent to the canteen."
    )

    if st.button("GO TO HOME"):

        st.session_state.payment_order = None

        navigate("home")


# =====================================================
# CUSTOMER ORDER HISTORY
# =====================================================

def history_page():

    st.title("📦 MY ORDER HISTORY")

    orders = load_data(ORDER_FILE)

    email = st.session_state.user["email"]

    my_orders = [
        order for order in orders
        if order.get("email") == email
    ]

    if not my_orders:

        st.info("You have not placed any orders yet.")

    for order in reversed(my_orders):

        with st.expander(
            f"{order['token']} - ₹{order['total']}"
        ):

            st.write("Date:", order["date"])

            st.write("Status:", order["status"])

            st.write("Payment:", order["payment_status"])

            for item in order["items"]:

                st.write(
                    f"{item['name']} x {item['quantity']}"
                )

            if order.get("status") == "Pending":

                if st.button(
                    "CANCEL ORDER",
                    key=f"cancel_{order['token']}",
                    type="secondary"
                ):

                    latest_orders = load_data(ORDER_FILE)

                    cancelled = False

                    for saved_order in latest_orders:

                        if (
                            saved_order.get("token") == order.get("token")
                            and saved_order.get("email") == email
                            and saved_order.get("status") == "Pending"
                        ):

                            saved_order["status"] = "Cancelled"

                            saved_order["cancelled_at"] = (
                                datetime.now().strftime(
                                    "%d-%m-%Y %I:%M %p"
                                )
                            )

                            send_notification(
                                saved_order,
                                f"Your order {saved_order['token']} has been cancelled."
                            )

                            cancelled = True

                            break

                    if cancelled:

                        save_data(ORDER_FILE, latest_orders)

                        st.success("Your order has been cancelled.")

                    else:

                        st.warning(
                            "This order can no longer be cancelled."
                        )

                    st.rerun()

            elif order.get("status") == "Cancelled":

                st.warning("This order was cancelled.")

            else:

                st.caption(
                    "Orders can only be cancelled while their status is Pending."
                )

    if st.button("BACK HOME"):

        navigate("home")


# =====================================================
# CUSTOMER NOTIFICATIONS
# =====================================================

def notifications_page():

    st.title("🔔 MY NOTIFICATIONS")

    notifications = load_data(NOTIFICATION_FILE)

    email = st.session_state.user["email"]

    my_notifications = [
        n for n in notifications
        if n.get("email") == email
    ]

    if not my_notifications:

        st.info("No notifications yet.")

    for notification in reversed(my_notifications):

        st.success(notification["message"])

        st.caption(
            f"Token: {notification['token']} | "
            f"{notification['date']}"
        )

    if st.button("BACK HOME"):

        navigate("home")


# =====================================================
# JSON BACKUP FUNCTION
# =====================================================

def create_json_backup():

    backup_buffer = io.BytesIO()

    files_to_backup = [
        USER_FILE,
        ORDER_FILE,
        NOTIFICATION_FILE,
        FOOD_AVAILABILITY_FILE
    ]

    with zipfile.ZipFile(
        backup_buffer,
        "w",
        zipfile.ZIP_DEFLATED
    ) as archive:

        for file_path in files_to_backup:

            if file_path.exists():

                archive.write(
                    file_path,
                    arcname=file_path.name
                )

            else:

                archive.writestr(
                    file_path.name,
                    "[]" if file_path != FOOD_AVAILABILITY_FILE else "{}"
                )

    backup_buffer.seek(0)

    return backup_buffer.getvalue()


# =====================================================
# ADMIN DASHBOARD
# =====================================================

def admin_page():

    st.title("👨‍💼 ADMIN DASHBOARD")

    orders = load_data(ORDER_FILE)

    users = load_data(USER_FILE)

    total_sales = sum(
        o["total"] for o in orders
        if o["payment_status"] == "Successful (Demo)"
        and o.get("status") != "Cancelled"
    )

    c1, c2, c3 = st.columns(3)

    c1.metric(
        "Total Customers",
        sum(
            1 for u in users
            if u.get("role") == "customer"
        )
    )

    c2.metric(
        "Total Orders",
        len(orders)
    )

    c3.metric(
        "Total Sales",
        f"₹{total_sales}"
    )

    st.divider()

    # JSON BACKUP

    st.subheader("🗂️ JSON Data Backup")

    st.write(
        "Download a ZIP backup containing customer records, orders, "
        "notifications and food availability settings."
    )

    backup_name = datetime.now().strftime(
        "DBIT_Canteen_Backup_%Y%m%d_%H%M%S.zip"
    )

    st.download_button(
        "DOWNLOAD JSON BACKUP",
        data=create_json_backup(),
        file_name=backup_name,
        mime="application/zip",
        use_container_width=True
    )

    st.divider()

    # CUSTOMER ORDERS

    st.subheader("📦 All Customer Orders")

    if not orders:

        st.info("No orders have been placed yet.")

    for order in reversed(orders):

        with st.expander(
            f"{order['token']} - "
            f"{order['customer']} - ₹{order['total']}"
        ):

            st.write("Customer:", order["customer"])

            st.write("Email:", order["email"])

            st.write(
                "Mobile:",
                order.get("phone", "Not provided")
            )

            st.write("Date:", order["date"])

            st.write("Payment:", order["payment_status"])

            st.write("Status:", order["status"])

            st.write("Items:")

            for item in order["items"]:

                st.write(
                    f"{item['name']} x {item['quantity']}"
                )

            st.write(
                f"Total: ₹{order['total']}"
            )

            if order["status"] == "Ready for Pickup":

                st.success("Food is ready for pickup.")

                if order.get("whatsapp_sent"):

                    st.success(
                        "WhatsApp message accepted by Meta."
                    )

                else:

                    st.warning(
                        order.get(
                            "whatsapp_status",
                            "WhatsApp message not sent."
                        )
                    )

                    if st.button(
                        "RETRY WHATSAPP MESSAGE",
                        key=f"retry_{order['token']}"
                    ):

                        sent, message = send_whatsapp_ready_message(
                            order
                        )

                        for saved_order in orders:

                            if saved_order["token"] == order["token"]:

                                saved_order["whatsapp_sent"] = sent

                                saved_order["whatsapp_status"] = message

                        save_data(ORDER_FILE, orders)

                        if sent:

                            st.success(message)

                        else:

                            st.error(message)

                        st.rerun()

            elif order["status"] == "Collected":

                st.success("Food has been collected.")

    st.divider()

    if st.button("LOGOUT"):

        st.session_state.user = None

        navigate("login")
       # =====================================================
# STAFF DASHBOARD
# =====================================================

def staff_page():

    st.title("👨‍🍳 CANTEEN STAFF DASHBOARD")

    # FOOD AVAILABILITY MANAGEMENT

    st.subheader("🍽️ Food Availability Management")

    st.caption(
        "Staff can mark menu items as Available or Unavailable."
    )

    availability = load_food_availability()

    with st.expander(
        "Manage Food Availability",
        expanded=False
    ):

        for start in range(0, len(MENU), 3):

            columns = st.columns(3)

            for col, item in zip(
                columns,
                MENU[start:start + 3]
            ):

                with col:

                    with st.container(border=True):

                        st.write(
                            f"**{item['emoji']} {item['name']}**"
                        )

                        current_available = availability.get(
                            str(item["id"]),
                            True
                        )

                        selected_status = st.selectbox(
                            "Availability",
                            ["Available", "Unavailable"],
                            index=(
                                0 if current_available else 1
                            ),
                            key=f"availability_select_{item['id']}"
                        )

                        if st.button(
                            "SAVE",
                            key=f"availability_save_{item['id']}",
                            use_container_width=True
                        ):

                            latest_availability = (
                                load_food_availability()
                            )

                            latest_availability[str(item["id"])] = (
                                selected_status == "Available"
                            )

                            save_food_availability(
                                latest_availability
                            )

                            st.success(
                                f"{item['name']} availability updated."
                            )

                            st.rerun()

    st.divider()

    # ACTIVE ORDERS

    st.subheader("📦 Active Orders")

    orders = load_data(ORDER_FILE)

    pending_orders = [
        o for o in orders
        if o.get("status") not in [
            "Collected",
            "Cancelled"
        ]
    ]

    if not pending_orders:

        st.info("No active orders.")

    cancelled_count = sum(
        1 for order in orders
        if order.get("status") == "Cancelled"
    )

    if cancelled_count:

        st.caption(
            f"Cancelled orders recorded: {cancelled_count}"
        )

    for order in reversed(pending_orders):

        with st.container(border=True):

            st.subheader(
                f"🎫 TOKEN: {order['token']}"
            )

            st.write(
                "Customer:",
                order["customer"]
            )

            st.write(
                "Mobile:",
                order.get("phone", "Not provided")
            )

            st.write(
                "Order Date:",
                order["date"]
            )

            st.write("Items:")

            for item in order["items"]:

                st.write(
                    f"{item['name']} x {item['quantity']}"
                )

            st.write(
                f"Total: ₹{order['total']}"
            )

            st.write(
                "Current Status:",
                order["status"]
            )

            options = [
                "Pending",
                "Preparing",
                "Ready for Pickup",
                "Collected"
            ]

            current_index = (
                options.index(order["status"])
                if order["status"] in options
                else 0
            )

            new_status = st.selectbox(
                "Update Order Status",
                options,
                index=current_index,
                key=f"status_{order['token']}"
            )

            if st.button(
                "UPDATE STATUS",
                key=f"update_{order['token']}"
            ):

                whatsapp_result = None

                for saved_order in orders:

                    if saved_order["token"] == order["token"]:

                        old_status = saved_order.get("status")

                        saved_order["status"] = new_status

                        # NOTIFICATION WHEN FOOD IS READY

                        if (
                            new_status == "Ready for Pickup"
                            and old_status != "Ready for Pickup"
                        ):

                            message = (
                                f"Your food for token "
                                f"{saved_order['token']} "
                                f"is ready for pickup! "
                                f"Please collect it from DBIT Canteen."
                            )

                            if not saved_order.get(
                                "notification_sent"
                            ):

                                send_notification(
                                    saved_order,
                                    message
                                )

                                saved_order["notification_sent"] = True

                            # WHATSAPP MESSAGE

                            if not saved_order.get("whatsapp_sent"):

                                sent, result_message = (
                                    send_whatsapp_ready_message(
                                        saved_order
                                    )
                                )

                                saved_order["whatsapp_sent"] = sent

                                saved_order["whatsapp_status"] = (
                                    result_message
                                )

                                whatsapp_result = (
                                    sent,
                                    result_message
                                )

                save_data(ORDER_FILE, orders)

                st.success("Order status updated!")

                if new_status == "Ready for Pickup":

                    if whatsapp_result:

                        if whatsapp_result[0]:

                            st.success(
                                "WhatsApp message accepted by Meta."
                            )

                        else:

                            st.warning(
                                whatsapp_result[1]
                            )

                    else:

                        st.info(
                            "Website notification already exists. "
                            "Check Admin Dashboard for WhatsApp status."
                        )

                st.rerun()

    if st.button("LOGOUT"):

        st.session_state.user = None

        navigate("login")


# =====================================================
# MAIN PAGE ROUTING
# =====================================================

page = st.session_state.page

if page == "register":

    register_page()

elif page == "login":

    login_page()

elif page == "home":

    if st.session_state.user:

        home_page()

    else:

        navigate("login")

elif page == "menu":

    if st.session_state.user:

        menu_page()

    else:

        navigate("login")

elif page == "cart":

    if st.session_state.user:

        cart_page()

    else:

        navigate("login")

elif page == "payment":

    if st.session_state.user:

        payment_page()

    else:

        navigate("login")

elif page == "receipt":

    if st.session_state.user:

        receipt_page()

    else:

        navigate("login")

elif page == "history":

    if st.session_state.user:

        history_page()

    else:

        navigate("login")

elif page == "notifications":

    if st.session_state.user:

        notifications_page()

    else:

        navigate("login")

elif page == "admin":

    if (
        st.session_state.user
        and st.session_state.user.get("role") == "admin"
    ):

        admin_page()

    else:

        navigate("login")

elif page == "staff":

    if (
        st.session_state.user
        and st.session_state.user.get("role") == "staff"
    ):

        staff_page()

    else:

        navigate("login")
         