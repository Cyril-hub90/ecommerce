from flask import Blueprint, render_template, request, redirect, session, url_for, flash, jsonify, current_app
from werkzeug.security import generate_password_hash
from werkzeug.utils import secure_filename
from datetime import datetime
from MySQLdb.cursors import DictCursor
from app import mysql
import os

customer_bp = Blueprint('customer', __name__, url_prefix='/customer')


@customer_bp.route('/dashboard')
def dashboard():
    if 'user_id' not in session:
        return redirect(url_for('auth.login'))

    search = request.args.get('search', '')
    category = request.args.get('category', '')

    cur = mysql.connection.cursor(DictCursor)
    cur.execute("SELECT * FROM categories")
    categories = cur.fetchall()

    query = """
        SELECT products.*, categories.name AS category_name
        FROM products
        LEFT JOIN categories ON products.category_id = categories.id
        WHERE products.stock > 0
    """
    params = []
    if search:
        query += " AND products.name LIKE %s"
        params.append(f"%{search}%")
    if category:
        query += " AND products.category_id = %s"
        params.append(category)

    cur.execute(query, params)
    products = cur.fetchall()
    cur.close()

    for product in products:
        image_path = os.path.join(current_app.static_folder, 'images', 'products', product['image'] or '')
        if not product.get('image') or not os.path.isfile(image_path):
            product['image'] = 'layout/unavailable.png'
        else:
            product['image'] = 'products/' + product['image']

    return render_template(
        'dashboard.html',
        products=products,
        categories=categories,
        search=search,
        selected_category=category
    )

@customer_bp.route('/product/<int:product_id>')
def product_detail(product_id):
    cur = mysql.connection.cursor()
    cur.execute("SELECT p.*, c.name AS category_name FROM products p LEFT JOIN categories c ON p.category_id=c.id WHERE p.id=%s", (product_id,))
    product = cur.fetchone()
    cur.close()

    if not product:
        flash("Product not found.", "danger")
        return redirect(url_for('customer.dashboard'))

    return render_template('product_detail.html', product=product)



@customer_bp.route("/add_to_cart", methods=["POST"])
def add_to_cart():
    if "user_id" not in session:
        return jsonify({"success": False, "message": "Please login first."}), 401

    user_id = session["user_id"]
    data = request.get_json()
    product_id = data.get("product_id")
    quantity = int(data.get("quantity", 1))

    cur = mysql.connection.cursor(DictCursor)
    cur.execute("SELECT id, quantity FROM cart WHERE user_id=%s AND product_id=%s", (user_id, product_id))
    existing = cur.fetchone()

    if existing:
        new_qty = existing['quantity'] + quantity
        cur.execute("UPDATE cart SET quantity=%s WHERE id=%s", (new_qty, existing['id']))
    else:
        cur.execute("INSERT INTO cart (user_id, product_id, quantity) VALUES (%s, %s, %s)", (user_id, product_id, quantity))

    mysql.connection.commit()
    cur.close()
    return jsonify({"success": True, "message": "Product added to cart!"})


@customer_bp.route("/cart")
def cart():
    if "user_id" not in session:
        return redirect(url_for("auth.login"))

    user_id = session["user_id"]
    cur = mysql.connection.cursor(DictCursor)
    cur.execute("""
        SELECT cart.id AS cart_id, products.id AS product_id, products.name, products.price, 
               cart.quantity, products.image, products.stock
        FROM cart
        JOIN products ON cart.product_id = products.id
        WHERE cart.user_id=%s
    """, (user_id,))
    rows = cur.fetchall()
    cur.close()

    cart_items = []
    total_amount = 0
    for row in rows:
        image_file = row.get('image') or ''
        image_path = os.path.join(current_app.static_folder, 'images', 'products', image_file)

        if not image_file or not os.path.isfile(image_path):
            image_file = 'images/layout/unavailable.png'
        else:
            image_file = 'images/products/' + image_file

        cart_items.append({
            'cart_id': row['cart_id'],
            'product_id': row['product_id'],
            'name': row['name'],
            'price': row['price'],
            'quantity': row['quantity'],
            'image': image_file,
            'stock': row['stock']
        })
        total_amount += row['price'] * row['quantity']

    return render_template(
        "cart.html",
        cart_items=cart_items,
        total_amount=total_amount
    )


@customer_bp.route("/update_cart", methods=["POST"])
def update_cart():
    if "user_id" not in session:
        return jsonify({"success": False, "message": "Please login first"}), 401

    data = request.get_json()
    cart_id = int(data.get("cart_id"))
    quantity = int(data.get("quantity"))
    user_id = session["user_id"]

    cur = mysql.connection.cursor(DictCursor)
    cur.execute("UPDATE cart SET quantity=%s WHERE id=%s AND user_id=%s", (quantity, cart_id, user_id))
    mysql.connection.commit()

    cur.execute("""
        SELECT SUM(c.quantity * p.price) AS total_amount
        FROM cart c
        JOIN products p ON c.product_id = p.id
        WHERE c.user_id = %s
    """, (user_id,))
    total = cur.fetchone()['total_amount'] or 0
    cur.close()

    return jsonify({"success": True, "total_amount": total, "message": "Cart updated successfully"})


@customer_bp.route("/remove_cart_item/<int:cart_id>")
def remove_cart_item(cart_id):
    if "user_id" not in session:
        return redirect(url_for("auth.login"))

    user_id = session["user_id"]
    cur = mysql.connection.cursor()
    cur.execute("DELETE FROM cart WHERE id=%s AND user_id=%s", (cart_id, user_id))
    mysql.connection.commit()
    cur.close()

    flash("Item removed from cart.", "cart-warning")
    return redirect(url_for("customer.cart"))


@customer_bp.route('/checkout', methods=['GET', 'POST'])
def checkout():
    if "user_id" not in session:
        return redirect(url_for("auth.login"))

    user_id = session["user_id"]
    cur = mysql.connection.cursor(DictCursor)

    cur.execute("""
        SELECT cart.id AS cart_id, products.id AS product_id, products.name, products.price, 
               cart.quantity, products.stock
        FROM cart
        JOIN products ON cart.product_id = products.id
        WHERE cart.user_id=%s
    """, (user_id,))
    cart_items = cur.fetchall()

    if not cart_items:
        flash("Your cart is empty.", "danger")
        return redirect(url_for("customer.dashboard"))

    total_amount = sum(item['price'] * item['quantity'] for item in cart_items)

    if request.method == 'POST':
        payment_method = request.form['payment_method']
        address = request.form['address']  

        cur.execute("""
            INSERT INTO orders (user_id, total_amount, status, address, order_date, created_at, updated_at)
            VALUES (%s, %s, %s, %s, NOW(), NOW(), NOW())
        """, (user_id, total_amount, 'Pending', address))
        mysql.connection.commit()
        order_id = cur.lastrowid

        for item in cart_items:
            cur.execute("""
                INSERT INTO order_items (order_id, product_id, quantity, price)
                VALUES (%s, %s, %s, %s)
            """, (order_id, item['product_id'], item['quantity'], item['price']))
            cur.execute(
                "UPDATE products SET stock = stock - %s WHERE id = %s",
                (item['quantity'], item['product_id'])
            )

        if payment_method == 'Online':
            proof_file = request.files.get('proof')
            proof_filename = None
            if proof_file and proof_file.filename != '':
                proof_filename = secure_filename(proof_file.filename)
                proof_path = os.path.join('static/payments', proof_filename)
                proof_file.save(proof_path)

            cur.execute("""
                INSERT INTO payments (order_id, payment_method, proof, payment_date)
                VALUES (%s, %s, %s, NOW())
            """, (order_id, payment_method, proof_filename))
        else:
            cur.execute("""
                INSERT INTO payments (order_id, payment_method, payment_date)
                VALUES (%s, %s, NOW())
            """, (order_id, payment_method))

        cur.execute("DELETE FROM cart WHERE user_id=%s", (user_id,))
        mysql.connection.commit()
        cur.close()

        flash("Your order has been placed successfully!", "success")
        return redirect(url_for("customer.orders"))

    cur.close()
    return render_template("checkout.html", cart_items=cart_items, total_amount=total_amount)




@customer_bp.route('/orders')
def orders():
    if 'user_id' not in session:
        return redirect(url_for('auth.login'))
    
    user_id = session['user_id']
    cur = mysql.connection.cursor(DictCursor)

    per_page = 5
    page = request.args.get('page', 1, type=int)
    status_filter = request.args.get('status', 'All')

    status_list = ['Pending', 'Approved', 'Shipped', 'Out for Delivery', 'Delivered', 'Declined']

    if status_filter not in status_list and status_filter != 'All':
        status_filter = 'All'

    where_clause = "WHERE user_id = %s"
    params = [user_id]

    if status_filter != 'All':
        where_clause += " AND status = %s"
        params.append(status_filter)

    cur.execute(f"SELECT COUNT(*) AS total FROM orders {where_clause}", params)
    total_orders = cur.fetchone()['total']
    total_pages = (total_orders + per_page - 1) // per_page
    offset = (page - 1) * per_page

    cur.execute(f"""
        SELECT id, total_amount, status, decline_reason, address, order_date
        FROM orders
        {where_clause}
        ORDER BY order_date DESC
        LIMIT %s OFFSET %s
    """, params + [per_page, offset])
    orders_list = cur.fetchall() or []

    for order in orders_list:
        seq = order['id'] % 1000
        date_str = order['order_date'].strftime('%d%m%y') if order['order_date'] else '000000'
        order['display_number'] = f"ORD-{date_str}-{seq:03d}"
        order['order_date_str'] = order['order_date'].strftime('%Y-%m-%d %H:%M') if order['order_date'] else ''

        cur.execute("""
            SELECT p.name, p.image, oi.quantity, oi.price
            FROM order_items oi
            JOIN products p ON oi.product_id = p.id
            WHERE oi.order_id = %s
        """, (order['id'],))
        items = cur.fetchall() or []

        for item in items:
            image_file = item.get('image') or ''
            image_path = os.path.join(
                current_app.static_folder, 'images', 'products', image_file
            )

            if not image_file or not os.path.isfile(image_path):
                item['image'] = 'images/layout/unavailable.png'
            else:
                item['image'] = 'images/products/' + image_file

        order['order_items'] = items

    cur.close()
    return render_template(
        'orders.html',
        orders=orders_list,
        page=page,
        total_pages=total_pages,
        current_status=status_filter
    )


@customer_bp.route('/orders/receive/<int:order_id>', methods=['POST'])
def mark_order_received(order_id):
    if 'user_id' not in session:
        return redirect(url_for('auth.login'))

    cur = mysql.connection.cursor(DictCursor)
    cur.execute("SELECT status, user_id FROM orders WHERE id = %s", (order_id,))
    order = cur.fetchone()

    if not order or order['user_id'] != session['user_id']:
        flash("Unauthorized action.", "danger")
        return redirect(url_for('customer.orders'))

    if order['status'] == 'Out for Delivery':
        cur.execute("UPDATE orders SET status = 'Delivered' WHERE id = %s", (order_id,))
        mysql.connection.commit()
        flash("Your order has been marked as delivered.", "success")

        cur.close()
        return redirect(url_for('customer.orders', status='Delivered'))
    else:
        flash("This order cannot be marked as received.", "warning")

    cur.close()
    return redirect(url_for('customer.orders', status=order['status']))






@customer_bp.route('/profile', methods=['GET', 'POST'])
def profile():
    if 'user_id' not in session:
        return redirect(url_for('auth.login'))
    
    user_id = session['user_id']
    cur = mysql.connection.cursor(DictCursor)

    cur.execute("SELECT * FROM users WHERE id = %s", (user_id,))
    user = cur.fetchone()

    if not user:
        flash("User not found.", "profile-danger")
        return redirect(url_for('customer.dashboard'))

    edit_mode = request.args.get('edit', '0') == '1'

    if request.method == 'POST':
        name = request.form['name'].strip()
        email = request.form['email'].strip()
        password = request.form.get('password', '').strip()

        if email != user['email']:
            cur.execute(
                "SELECT id FROM users WHERE email = %s AND id != %s",
                (email, user_id)
            )
            if cur.fetchone():
                flash("Email already exists.", "profile-danger")
                return redirect(url_for('customer.profile', edit=1))

        update_fields = []
        update_values = []

        if name != user['name']:
            update_fields.append("name=%s")
            update_values.append(name)

        if email != user['email']:
            update_fields.append("email=%s")
            update_values.append(email)

        if password:
            if len(password) < 6:
                flash("Password must be at least 6 characters.", "profile-danger")
                return redirect(url_for('customer.profile', edit=1))

            hashed_password = generate_password_hash(password)
            update_fields.append("password=%s")
            update_values.append(hashed_password)

        if update_fields:
            update_fields.append("updated_at=NOW()")
            query = f"""
                UPDATE users
                SET {', '.join(update_fields)}
                WHERE id=%s
            """
            update_values.append(user_id)
            cur.execute(query, tuple(update_values))
            mysql.connection.commit()
            flash("Profile updated successfully.", "profile-success")
        else:
            flash("No changes detected.", "profile-info")

        return redirect(url_for('customer.profile'))

    cur.close()

    return render_template(
        'profile.html',
        user=user,
        edit_mode=edit_mode
    )

