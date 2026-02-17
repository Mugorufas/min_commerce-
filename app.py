from flask import Flask, render_template, request, redirect, session, url_for
from flask_mysqldb import MySQL
from flask_bcrypt import Bcrypt
from config import Config

app = Flask(__name__)
app.config.from_object(Config)

mysql = MySQL(app)
bcrypt = Bcrypt(app)


@app.route("/")
def index():
    cur = mysql.connection.cursor()
    cur.execute("SELECT * FROM products WHERE is_featured = TRUE")
    products = cur.fetchall()
    cur.close()

    return render_template("index.html", products=products)


@app.route("/register", methods=["GET", "POST"])
def register():
    if request.method == "POST":
        name = request.form["name"]
        email = request.form["email"]
        password = bcrypt.generate_password_hash(request.form["password"]).decode("utf-8")

        cur = mysql.connection.cursor()
        cur.execute("INSERT INTO users (name, email, password, role) VALUES (%s, %s, %s, %s)",
                    (name, email, password, "buyer"))
        mysql.connection.commit()
        cur.close()

        return redirect(url_for("login"))

    return render_template("register.html")


@app.route("/login", methods=["GET", "POST"])
def login():
    if request.method == "POST":
        email = request.form["email"]
        password = request.form["password"]

        cur = mysql.connection.cursor()
        cur.execute("SELECT * FROM users WHERE email = %s", (email,))
        user = cur.fetchone()
        cur.close()

        if user and bcrypt.check_password_hash(user[3], password):
            session["user_id"] = user[0]
            session["role"] = user[4]
            return redirect(url_for("index"))

        return "Invalid Credentials"

    return render_template("login.html")


@app.route("/add_product", methods=["GET", "POST"])
def add_product():
    if "user_id" not in session or session["role"] != "seller":
        return redirect(url_for("login"))

    if request.method == "POST":
        name = request.form["name"]
        price = request.form["price"]
        stock = request.form["stock"]

        cur = mysql.connection.cursor()
        cur.execute("""
            INSERT INTO products (name, price, stock, seller_id, is_featured)
            VALUES (%s, %s, %s, %s, %s)
        """, (name, price, stock, session["user_id"], True))

        mysql.connection.commit()
        cur.close()

        return redirect(url_for("index"))

    return render_template("add_product.html")


@app.route("/search")
def search():
    query = request.args.get("q")

    cur = mysql.connection.cursor()
    cur.execute("SELECT * FROM products WHERE name LIKE %s", (f"%{query}%",))
    products = cur.fetchall()
    cur.close()

    return render_template("index.html", products=products)


@app.route("/add_to_cart/<int:product_id>")
def add_to_cart(product_id):
    if "user_id" not in session:
        return redirect(url_for("login"))

    user_id = session["user_id"]

    cur = mysql.connection.cursor()

    # Check if product already in cart
    cur.execute("""
        SELECT * FROM cart 
        WHERE user_id = %s AND product_id = %s
    """, (user_id, product_id))

    existing_item = cur.fetchone()

    if existing_item:
        # Update quantity
        cur.execute("""
            UPDATE cart 
            SET quantity = quantity + 1
            WHERE user_id = %s AND product_id = %s
        """, (user_id, product_id))
    else:
        # Insert new item
        cur.execute("""
            INSERT INTO cart (user_id, product_id, quantity)
            VALUES (%s, %s, 1)
        """, (user_id, product_id))

    mysql.connection.commit()
    cur.close()

    return redirect(url_for("view_cart"))


@app.route("/cart")
def view_cart():
    if "user_id" not in session:
        return redirect(url_for("login"))

    user_id = session["user_id"]

    cur = mysql.connection.cursor()

    cur.execute("""
        SELECT products.id, products.name, products.price, cart.quantity
        FROM cart
        JOIN products ON cart.product_id = products.id
        WHERE cart.user_id = %s
    """, (user_id,))

    cart_items = cur.fetchall()
    cur.close()

    total = sum(item[2] * item[3] for item in cart_items)

    return render_template("cart.html", cart_items=cart_items, total=total)


@app.route("/remove_from_cart/<int:product_id>")
def remove_from_cart(product_id):
    if "user_id" not in session:
        return redirect(url_for("login"))

    user_id = session["user_id"]

    cur = mysql.connection.cursor()
    cur.execute("""
        DELETE FROM cart 
        WHERE user_id = %s AND product_id = %s
    """, (user_id, product_id))

    mysql.connection.commit()
    cur.close()

    return redirect(url_for("view_cart"))


@app.route("/update_cart/<int:product_id>", methods=["POST"])
def update_cart(product_id):
    quantity = request.form["quantity"]
    user_id = session["user_id"]

    cur = mysql.connection.cursor()
    cur.execute("""
        UPDATE cart
        SET quantity = %s
        WHERE user_id = %s AND product_id = %s
    """, (quantity, user_id, product_id))

    mysql.connection.commit()
    cur.close()

    return redirect(url_for("view_cart"))


@app.route("/checkout")
def checkout():
    if "user_id" not in session:
        return redirect(url_for("login"))

    user_id = session["user_id"]
    cur = mysql.connection.cursor()

    # Get cart items with product info
    cur.execute("""
        SELECT products.id, products.price, cart.quantity, products.stock
        FROM cart
        JOIN products ON cart.product_id = products.id
        WHERE cart.user_id = %s
    """, (user_id,))

    cart_items = cur.fetchall()

    if not cart_items:
        return "Cart is empty"

    total = 0

    # Check stock + calculate total
    for item in cart_items:
        product_id = item[0]
        price = item[1]
        quantity = item[2]
        stock = item[3]

        if quantity > stock:
            return f"Not enough stock for product ID {product_id}"

        total += price * quantity

    # Create order
    cur.execute("""
        INSERT INTO orders (user_id, total_amount, status)
        VALUES (%s, %s, %s)
    """, (user_id, total, "paid"))

    mysql.connection.commit()

    order_id = cur.lastrowid

    # Insert order items + reduce stock
    for item in cart_items:
        product_id = item[0]
        price = item[1]
        quantity = item[2]

        # Insert into order_items
        cur.execute("""
            INSERT INTO order_items (order_id, product_id, quantity, price)
            VALUES (%s, %s, %s, %s)
        """, (order_id, product_id, quantity, price))

        # Reduce stock
        cur.execute("""
            UPDATE products
            SET stock = stock - %s
            WHERE id = %s
        """, (quantity, product_id))

    # Clear cart
    cur.execute("DELETE FROM cart WHERE user_id = %s", (user_id,))

    mysql.connection.commit()
    cur.close()

    return redirect(url_for("order_success"))


@app.route("/order_success")
def order_success():
    return "Order placed successfully!"


@app.route("/logout")
def logout():
    session.clear()
    return redirect(url_for("index"))


if __name__ == "__main__":
    app.run(debug=True)
