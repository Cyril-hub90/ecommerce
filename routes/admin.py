from flask import Blueprint, render_template, request, redirect, url_for, flash, current_app, send_file, session, jsonify
from werkzeug.security import generate_password_hash
from werkzeug.utils import secure_filename
from datetime import datetime, timedelta
from models import db, User, Product, Category, Order, OrderItem, Payment
from utils.decorators import admin_required 
from utils.helpers import time_ago 
from sqlalchemy import func
from reportlab.lib.pagesizes import letter
from reportlab.pdfgen import canvas
import os
import io
import re


admin_bp = Blueprint('admin', __name__, url_prefix='/admin')

@admin_bp.route('/dashboard')
@admin_required
def dashboard():
    today = datetime.now().date()
    week_ago = today - timedelta(days=7)
    first_of_month = today.replace(day=1)

    daily_sales = db.session.query(db.func.coalesce(db.func.sum(Order.total_amount), 0))\
        .filter(db.func.date(Order.order_date) == today)\
        .filter(Order.status == 'Delivered').scalar()

    weekly_sales = db.session.query(db.func.coalesce(db.func.sum(Order.total_amount), 0))\
        .filter(db.func.date(Order.order_date) >= week_ago)\
        .filter(Order.status == 'Delivered').scalar()

    monthly_sales = db.session.query(db.func.coalesce(db.func.sum(Order.total_amount), 0))\
        .filter(db.func.date(Order.order_date) >= first_of_month)\
        .filter(Order.status == 'Delivered').scalar()

    recent_updates_raw = db.session.query(
        Order.id.label('order_id'),
        Order.updated_at
    ).order_by(Order.updated_at.desc()).limit(5).all()

    recent_updates = []
    for upd in recent_updates_raw:
        order = Order.query.get(upd.order_id)
        seq = order.id % 1000
        date_str = order.order_date.strftime('%d%m%y') if order.order_date else '000000'
        ord_ref = f"ORD-{date_str}-{seq:03d}"

        status_message_map = {
            'Pending': 'is pending approval.',
            'Approved': 'has been approved.',
            'Shipped': 'is shipped.',
            'Out for Delivery': 'is out for delivery.',
            'Delivered': 'has been delivered.',
            'Declined': 'has been declined.'
        }
        message = status_message_map.get(order.status, f'status updated to {order.status}.')

        recent_updates.append({
            'order_id': order.id,
            'display_number': ord_ref,
            'message': message,
            'time_ago': time_ago(upd.updated_at) 
        })


    recent_orders_raw = db.session.query(
        Order.id,
        Order.status,
        Order.total_amount,
        Order.order_date,
        User.name.label('customer_name'),
        db.func.group_concat(Product.name).label('product_names')
    ).join(User, User.id == Order.user_id)\
     .join(OrderItem, OrderItem.order_id == Order.id)\
     .join(Product, Product.id == OrderItem.product_id)\
     .group_by(Order.id)\
     .order_by(Order.order_date.desc())\
     .limit(8).all()

    recent_orders = []
    for order in recent_orders_raw:
        seq = order.id % 1000
        date_str = order.order_date.strftime('%d%m%y') if order.order_date else '000000'
        recent_orders.append({
            'id': order.id,
            'status': order.status,
            'total_amount': order.total_amount,
            'order_date': order.order_date,
            'customer_name': order.customer_name,
            'product_names': order.product_names,
            'display_number': f"ORD-{date_str}-{seq:03d}"
        })

    top_products = db.session.query(
        Product.name,
        db.func.sum(OrderItem.quantity).label('units_sold')
    ).join(OrderItem, OrderItem.product_id == Product.id)\
     .join(Order, Order.id == OrderItem.order_id)\
     .filter(Order.status == 'Delivered')\
     .group_by(Product.id)\
     .order_by(db.desc('units_sold'))\
     .limit(5).all()

    return render_template(
        'admin/dashboard.html',
        daily_sales=daily_sales,
        weekly_sales=weekly_sales,
        monthly_sales=monthly_sales,
        recent_updates=recent_updates,
        recent_orders=recent_orders,
        top_products=top_products,
        active='dashboard'
    )

@admin_bp.route('/products')
@admin_required
def products():
    page = request.args.get('page', 1, type=int)
    per_page = 10
    search_query = request.args.get('search', '', type=str)

    query = Product.query
    if search_query:
        search_like = f"%{search_query}%"
        query = query.filter(Product.name.ilike(search_like))

    paginated = query.order_by(Product.updated_at.desc()).paginate(
        page=page, per_page=per_page, error_out=False
    )
    products_list = paginated.items

    products = []
    for p in products_list:
        img_file = p.image or ''
        img_path = os.path.join(current_app.root_path, 'static', 'images', 'products', img_file)
        if not img_file or not os.path.isfile(img_path):
            image = 'images/layout/unavailable.png'
        else:
            image = f'images/products/{img_file}'

        category_name = getattr(p.category, 'name', 'N/A') if hasattr(p, 'category') else 'N/A'

        units_sold = db.session.query(func.coalesce(func.sum(OrderItem.quantity), 0)) \
                        .join(Order, Order.id == OrderItem.order_id) \
                        .filter(OrderItem.product_id == p.id, Order.status == 'delivered') \
                        .scalar()

        products.append({
            'id': p.id,
            'name': p.name or 'N/A',
            'category_id': p.category_id or None,
            'category_name': category_name,
            'price': p.price or 0,
            'stock': p.stock or 0,
            'image': image,
            'units_sold': units_sold,
            'created_at': p.created_at.strftime("%Y-%m-%d %H:%M:%S") if p.created_at else '',
            'updated_at': p.updated_at.strftime("%Y-%m-%d %H:%M:%S") if p.updated_at else ''
        })

    return render_template(
        'admin/products.html',
        products=products,
        page=page,
        total_pages=paginated.pages,
        search_query=search_query,
        active='products'
    )




@admin_bp.route('/product/add_stock_inline/<int:product_id>', methods=['POST'])
@admin_required
def add_stock_inline(product_id):
    product = Product.query.get_or_404(product_id)
    qty = request.form.get('quantity', '0')
    try:
        qty = int(qty)
        if qty < 1:
            raise ValueError
    except:
        flash("Quantity must be a positive integer.", "danger")
        return redirect(url_for('admin.products'))

    product.stock += qty
    product.updated_at = datetime.now()
    db.session.commit()
    flash(f"Added {qty} units to '{product.name}'. New stock: {product.stock}.", "success")
    return redirect(url_for('admin.products'))


@admin_bp.route('/product', methods=['GET', 'POST'])
@admin_bp.route('/product/<int:product_id>', methods=['GET', 'POST'])
@admin_required
def product_form(product_id=None):
    categories = Category.query.all()
    product = Product.query.get(product_id) if product_id else None

    if request.method == 'POST':
        name = request.form.get('name','').strip()
        description = request.form.get('description','').strip()
        price = request.form.get('price','').strip()
        stock = request.form.get('stock','').strip()
        category_id = request.form.get('category_id')
        image_file = request.files.get('image')
        remove_image = request.form.get('remove_image')

        errors = []

        if not name or len(name) > 100:
            errors.append("Name is required and must be ≤ 100 characters.")

        if not description or len(description) > 5000:
            errors.append("Description is required and must be ≤ 5000 characters.")

        try:
            price = float(price)
            if price < 0:
                errors.append("Price cannot be negative.")
        except ValueError:
            errors.append("Price must be a valid number.")

        try:
            stock = int(stock)
            if stock < 0:
                errors.append("Stock cannot be negative.")
        except ValueError:
            errors.append("Stock must be a valid integer.")

        if not category_id or not Category.query.get(category_id):
            errors.append("Category is required and must be valid.")

        allowed_exts = ('.png', '.jpg', '.jpeg', '.jfif', '.gif', '.webp')
        if image_file and image_file.filename:
            filename = secure_filename(image_file.filename)
            if not filename.lower().endswith(allowed_exts):
                errors.append("Invalid image type. Allowed: png, jpg, jpeg, jfif, gif, webp.")

        if errors:
            for e in errors:
                flash(e, 'danger')
            return redirect(request.url)

        image_filename = product.image if product else None
        image_dir = os.path.join(current_app.root_path, 'static', 'images', 'products')

        if remove_image and image_filename:
            old_path = os.path.join(image_dir, image_filename)
            if os.path.isfile(old_path):
                os.remove(old_path)
            image_filename = None

        if image_file and image_file.filename:
            if image_filename:
                old_path = os.path.join(image_dir, image_filename)
                if os.path.isfile(old_path):
                    os.remove(old_path)
            image_filename = secure_filename(image_file.filename)
            image_file.save(os.path.join(image_dir, image_filename))

        if product:
            product.name = name
            product.description = description
            product.price = price
            product.stock = stock
            product.category_id = category_id
            product.image = image_filename
            product.updated_at = datetime.now()
            flash(f"Product '{product.name}' updated successfully.", "success")
        else:
            new_product = Product(
                name=name,
                description=description,
                price=price,
                stock=stock,
                category_id=category_id,
                image=image_filename,
                created_at=datetime.now(),
                updated_at=datetime.now()
            )
            db.session.add(new_product)
            flash(f"Product '{name}' added successfully.", "success")

        db.session.commit()
        return redirect(url_for('admin.products'))

    return render_template('admin/product_form.html', product=product, categories=categories, active='products')


@admin_bp.route('/product/delete/<int:product_id>', methods=['POST'])
@admin_required
def product_delete(product_id):
    product = Product.query.get_or_404(product_id)
    image_dir = os.path.join(current_app.root_path, 'static', 'images', 'products')

    if product.image:
        img_path = os.path.join(image_dir, product.image)
        if os.path.isfile(img_path):
            os.remove(img_path)

    db.session.delete(product)
    db.session.commit()
    flash(f"Product '{product.name}' deleted successfully.", "danger")
    return redirect(url_for('admin.products'))


@admin_bp.route('/product/view/<int:product_id>')
@admin_required
def product_view(product_id):
    product = Product.query.get_or_404(product_id)
    category = Category.query.get(product.category_id)
    product.category_name = category.name if category else 'N/A'
    return render_template('admin/product_view.html', product=product, active='products')



@admin_bp.route('/categories')
@admin_required
def categories():
    page = request.args.get('page', 1, type=int)
    per_page = 10
    paginated = Category.query.order_by(Category.updated_at.desc()).paginate(
        page=page, per_page=per_page, error_out=False
    )
    categories = paginated.items

    return render_template(
        'admin/categories.html',
        categories=categories,
        active='categories',
        page=page,
        total_pages=paginated.pages
    )


@admin_bp.route('/category', methods=['GET','POST'])
@admin_bp.route('/category/<int:category_id>', methods=['GET','POST'])
@admin_required
def category_form(category_id=None):
    category = Category.query.get(category_id) if category_id else None

    if request.method == 'POST':
        raw_name = request.form.get('name', '')
        raw_description = request.form.get('description', '')

        name = raw_name.strip()
        description = raw_description.strip()

        name = re.sub(r'\s+', ' ', name)
        description = re.sub(r'\s+', ' ', description)

        errors = []

        if not name:
            errors.append("Name is required and cannot be empty or spaces only.")
        elif len(name) > 50:
            errors.append("Name must be 50 characters or fewer.")
        elif not re.match(r'^[A-Za-z0-9&_-]+(?: [A-Za-z0-9&_-]+)*$', name):
            errors.append(
                "Name can only contain letters, numbers, &, hyphens, underscores, "
                "and single spaces between words (no consecutive spaces)."
            )
        else:
            existing = Category.query.filter(
                db.func.lower(db.func.trim(Category.name)) == name.lower()
            ).first()
            if existing and (not category or existing.id != category.id):
                errors.append(f"A category with the name '{name}' already exists.")

        if not description:
            errors.append("Description is required and cannot be empty or spaces only.")
        elif len(description) > 1000:
            errors.append("Description must be 1000 characters or fewer.")
        elif re.search(r'<[^>]*>', description):
            errors.append("Description cannot contain HTML tags or scripts.")

        if errors:
            for e in errors:
                flash(e, 'danger')
            return redirect(request.url)

        if category:
            old_name = category.name
            category.name = name
            category.description = description
            category.updated_at = datetime.now()
            flash(f"Category '{old_name}' updated to '{name}' successfully.", 'category-success')
        else:
            new_category = Category(
                name=name,
                description=description,
                created_at=datetime.now(),
                updated_at=datetime.now()
            )
            db.session.add(new_category)
            flash(f"Category '{name}' added successfully.", 'category-success')

        db.session.commit()
        return redirect(url_for('admin.categories'))

    return render_template('admin/category_form.html', category=category, active='categories')

@admin_bp.route('/category/delete/<int:category_id>', methods=['POST'])
@admin_required
def category_delete(category_id):
    category = Category.query.get_or_404(category_id)
    name = category.name
    db.session.delete(category)
    db.session.commit()
    flash(f"Category '{name}' deleted successfully.", 'category-success')
    return redirect(url_for('admin.categories'))


@admin_bp.route('/category/view/<int:category_id>')
@admin_required
def category_view(category_id):
    category = Category.query.get_or_404(category_id)
    return render_template('admin/category_view.html', category=category, active='categories')



@admin_bp.route('/orders')
@admin_required
def orders():
    page = request.args.get('page', 1, type=int)
    per_page = 10

    paginated = Order.query.order_by(Order.order_date.desc()).paginate(
        page=page, per_page=per_page, error_out=False
    )
    orders_list = paginated.items

    if not orders_list:
        return render_template(
            'admin/orders.html',
            orders=[],
            page=page,
            total_pages=paginated.pages,
            active='orders'
        )

    orders_data = []

    user_map = {u.id: u.name for u in User.query.filter(User.id.in_([o.user_id for o in orders_list])).all()}

    order_ids = [o.id for o in orders_list]

    items_map = {}
    order_items = OrderItem.query.filter(OrderItem.order_id.in_(order_ids)).all()
    product_ids = [item.product_id for item in order_items]
    products_map = {p.id: p.name for p in Product.query.filter(Product.id.in_(product_ids)).all()}

    for item in order_items:
        items_map.setdefault(item.order_id, []).append({
            'name': products_map.get(item.product_id, 'N/A'),
            'quantity': item.quantity
        })

    payments = Payment.query.filter(Payment.order_id.in_(order_ids)).all()
    payment_map = {p.order_id: p.payment_method for p in payments}

    for o in orders_list:
        seq = o.id % 1000
        date_str = o.order_date.strftime('%d%m%y') if o.order_date else '000000'
        ord_ref = f"ORD-{date_str}-{seq:03d}"
        orders_data.append({
            'id': o.id,
            'ord_ref': ord_ref,
            'customer_name': user_map.get(o.user_id, 'N/A'),
            'products': items_map.get(o.id, []),
            'payment_method': payment_map.get(o.id, 'N/A'),
            'total_amount': o.total_amount or 0,
            'status': o.status,
            'order_date': o.order_date.strftime("%Y-%m-%d %H:%M:%S") if o.order_date else '',
            'decline_reason': o.decline_reason or ''
        })

    return render_template(
        'admin/orders.html',
        orders=orders_data,
        page=page,
        total_pages=paginated.pages,
        active='orders'
    )


@admin_bp.route('/orders/approve/<int:id>')
@admin_required
def approve_order(id):
    order = Order.query.get_or_404(id)
    seq = order.id % 1000
    date_str = order.order_date.strftime('%d%m%y') if order.order_date else '000000'
    ord_ref = f"ORD-{date_str}-{seq:03d}"

    if order.status == 'Pending':
        order.status = 'Approved'
        order.decline_reason = None
        db.session.commit()
        flash(f"Order {ord_ref} approved!", "order")
    else:
        flash(f"Cannot approve Order {ord_ref}: Current status is '{order.status}'.", "order")

    return redirect(url_for('admin.orders'))


@admin_bp.route('/orders/decline/<int:id>', methods=['POST'])
@admin_required
def decline_order(id):
    order = Order.query.get_or_404(id)
    reason = request.form.get('reason')
    seq = order.id % 1000
    date_str = order.order_date.strftime('%d%m%y') if order.order_date else '000000'
    ord_ref = f"ORD-{date_str}-{seq:03d}"

    if not reason:
        flash(f"Please provide a reason to decline Order {ord_ref}.", "order")
        return redirect(url_for('admin.orders'))

    if order.status not in ['Delivered', 'Declined']:
        order.status = 'Declined'
        order.decline_reason = reason
        db.session.commit()
        flash(f"Order {ord_ref} declined. Reason: {reason}", "order")
    else:
        flash(f"Cannot decline Order {ord_ref}: Already {order.status}.", "order")

    return redirect(url_for('admin.orders'))


@admin_bp.route('/orders/ship/<int:id>')
@admin_required
def ship_order(id):
    order = Order.query.get_or_404(id)
    seq = order.id % 1000
    date_str = order.order_date.strftime('%d%m%y') if order.order_date else '000000'
    ord_ref = f"ORD-{date_str}-{seq:03d}"

    if order.status == 'Approved':
        order.status = 'Shipped'
        db.session.commit()
        flash(f"Order {ord_ref} marked as Shipped!", "order")
    else:
        flash(f"Cannot ship Order {ord_ref}: Current status is '{order.status}'.", "order")

    return redirect(url_for('admin.orders'))


@admin_bp.route('/orders/out_for_delivery/<int:id>')
@admin_required
def out_for_delivery(id):
    order = Order.query.get_or_404(id)
    seq = order.id % 1000
    date_str = order.order_date.strftime('%d%m%y') if order.order_date else '000000'
    ord_ref = f"ORD-{date_str}-{seq:03d}"

    if order.status == 'Shipped':
        order.status = 'Out for Delivery'
        db.session.commit()
        flash(f"Order {ord_ref} marked as Out for Delivery!", "order")
    else:
        flash(f"Cannot mark Order {ord_ref} as Out for Delivery: Current status is '{order.status}'.", "order")

    return redirect(url_for('admin.orders'))



@admin_bp.route('/users')
@admin_required
def users():
    page = request.args.get('page', 1, type=int)
    per_page = 10

    paginated = User.query.order_by(User.id.asc()).paginate(
        page=page, per_page=per_page, error_out=False
    )
    users_list = paginated.items

    return render_template(
        'admin/users.html',
        users=users_list,
        page=page,
        total_pages=paginated.pages,
        active='users'
    )


@admin_bp.route('/users/toggle-status/<int:id>')
@admin_required
def toggle_user_status(id):
    user = User.query.get_or_404(id)

    user.status = 'inactive' if user.status == 'active' else 'active'
    db.session.commit()

    if user.status == 'inactive':
        flash(f"User {user.name} status updated to {user.status}.", "danger")
    else:
        flash(f"User {user.name} status updated to {user.status}.", "success")

    return redirect(url_for('admin.users', page=request.args.get('page', 1)))


@admin_bp.route('/users/reset-password/<int:id>')
@admin_required
def reset_user_password(id):
    user = User.query.get_or_404(id)

    if user.status != 'active':
        flash(f"Cannot reset password for inactive user {user.name}.", "warning")
        return redirect(url_for('admin.users', page=request.args.get('page', 1)))

    user.password = generate_password_hash("123456")
    db.session.commit()

    flash(f"{user.name}'s password has been reset to 123456.", "info")
    return redirect(url_for('admin.users', page=request.args.get('page', 1)))


@admin_bp.route('/reports')
@admin_required
def reports():
    today = datetime.now().date()
    first_of_month = today.replace(day=1)
    week_ago = today - timedelta(days=7)

    per_page = 10 

    daily_sales = db.session.query(func.coalesce(func.sum(Order.total_amount), 0))\
        .filter(func.date(Order.order_date) == today)\
        .filter(Order.status == 'Delivered').scalar()

    weekly_sales = db.session.query(func.coalesce(func.sum(Order.total_amount), 0))\
        .filter(func.date(Order.order_date) >= week_ago)\
        .filter(Order.status == 'Delivered').scalar()

    monthly_sales = db.session.query(func.coalesce(func.sum(Order.total_amount), 0))\
        .filter(func.date(Order.order_date) >= first_of_month)\
        .filter(Order.status == 'Delivered').scalar()

    daily_page = request.args.get('daily_page', 1, type=int)
    weekly_page = request.args.get('weekly_page', 1, type=int)
    monthly_page = request.args.get('monthly_page', 1, type=int)

    def get_orders(start_date=None, end_date=None, page=1):
        query = db.session.query(
            Order.id,
            Order.order_date,
            Order.total_amount,
            User.name.label('customer_name')
        ).join(User, User.id == Order.user_id)\
         .filter(Order.status == 'Delivered')
        if start_date:
            query = query.filter(func.date(Order.order_date) >= start_date)
        if end_date:
            query = query.filter(func.date(Order.order_date) <= end_date)
        query = query.order_by(Order.order_date.desc())

        total = query.count()
        total_pages = (total + per_page - 1) // per_page
        results = query.offset((page - 1) * per_page).limit(per_page).all()

        orders_list = []
        for o in results:
            seq = o.id % 1000
            date_str = o.order_date.strftime('%d%m%y') if o.order_date else '000000'
            orders_list.append({
                'ord_ref': f"ORD-{date_str}-{seq:03d}",
                'customer_name': o.customer_name,
                'order_date': o.order_date.strftime('%Y-%m-%d %H:%M'),
                'total_amount': o.total_amount
            })

        return orders_list, total_pages

    daily_orders, daily_total_pages = get_orders(start_date=today, page=daily_page)
    weekly_orders, weekly_total_pages = get_orders(start_date=week_ago, end_date=today, page=weekly_page)
    monthly_orders, monthly_total_pages = get_orders(start_date=first_of_month, end_date=today, page=monthly_page)

    return render_template(
        'admin/reports.html',
        daily_sales=daily_sales,
        weekly_sales=weekly_sales,
        monthly_sales=monthly_sales,
        daily_orders=daily_orders,
        weekly_orders=weekly_orders,
        monthly_orders=monthly_orders,
        daily_page=daily_page,
        weekly_page=weekly_page,
        monthly_page=monthly_page,
        daily_total_pages=daily_total_pages,
        weekly_total_pages=weekly_total_pages,
        monthly_total_pages=monthly_total_pages,
        active='reports'
    )


@admin_bp.route('/reports/pdf')
@admin_required
def reports_pdf():
    today = datetime.now().date()
    week_ago = today - timedelta(days=7)
    month_start = today.replace(day=1)

    periods = [
        ('Daily Sales (Today)', today, today),
        ('Weekly Sales (Last 7 Days)', week_ago, today),
        ('Monthly Sales (Current Month)', month_start, today)
    ]

    buffer = io.BytesIO()
    p = canvas.Canvas(buffer, pagesize=letter)
    width, height = letter

    p.setFont("Helvetica-Bold", 16)
    p.drawCentredString(width / 2, height - 50, "SALES REPORT")
    p.setFont("Helvetica", 9)
    p.drawString(50, height - 70, f"Generated on: {datetime.now().strftime('%Y-%m-%d %H:%M:%S')}")
    p.line(50, height - 75, 550, height - 75)

    y = height - 100
    for label, start_date, end_date in periods:
        orders_raw = db.session.query(
            Order.id, Order.order_date, Order.total_amount, User.name.label('customer_name')
        ).join(User, User.id == Order.user_id)\
         .filter(Order.status == 'Delivered')\
         .filter(func.date(Order.order_date) >= start_date)\
         .filter(func.date(Order.order_date) <= end_date)\
         .order_by(Order.order_date.asc())\
         .all()

        p.setFont("Helvetica-Bold", 12)
        p.drawString(50, y, label)
        y -= 20 

        p.setFont("Helvetica-Bold", 10)
        p.drawString(50, y, "Order Ref")
        p.drawString(200, y, "Customer")
        p.drawString(350, y, "Date")
        p.drawRightString(540, y, "Amount")
        y -= 18

        p.setFont("Helvetica", 9)
        total_revenue = 0

        if not orders_raw:
            p.drawCentredString(width / 2, y - 10, "No orders yet")
            y -= 18

        for o in orders_raw:
            if y < 60:
                p.showPage()
                y = height - 60
                p.setFont("Helvetica", 9)

            seq = o.id % 1000
            date_str = o.order_date.strftime('%d%m%y')
            ord_ref = f"ORD-{date_str}-{seq:03d}"

            p.drawString(50, y, ord_ref)
            p.drawString(200, y, o.customer_name)
            p.drawString(350, y, o.order_date.strftime('%Y-%m-%d'))
            p.drawRightString(540, y, f"P {o.total_amount:,.2f}")
            total_revenue += float(o.total_amount)
            y -= 18

        p.line(50, y - 5, 540, y - 5)
        p.setFont("Helvetica-Bold", 11)
        p.drawRightString(540, y - 20, f"Total Revenue: P {total_revenue:,.2f}")
        y -= 60 

    p.showPage()
    p.save()
    buffer.seek(0)

    return send_file(
        buffer,
        as_attachment=True,
        download_name="reports.pdf",
        mimetype="application/pdf"
    )


@admin_bp.route('/profile')
@admin_required
def view_profile():
    user_id = session.get('user_id')
    admin_user = User.query.get_or_404(user_id)
    return render_template('admin/profile.html', user=admin_user, active='')


@admin_bp.route('/profile/change-password', methods=['GET', 'POST'])
@admin_required
def change_password():
    user_id = session.get('user_id')
    user = User.query.get_or_404(user_id)

    if request.method == 'POST':
        new_pass = request.form.get('new_password')
        confirm_pass = request.form.get('confirm_password')

        if new_pass != confirm_pass:
            flash("Passwords do not match!", "danger") 
            return redirect(url_for('admin.change_password'))
        else:
            user.password = generate_password_hash(new_pass)
            db.session.commit()
            flash("Password updated successfully!", "success")
            return redirect(url_for('admin.view_profile'))

    return render_template('admin/change_password.html', active='')

