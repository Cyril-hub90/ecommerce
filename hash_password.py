import MySQLdb
from werkzeug.security import generate_password_hash

db = MySQLdb.connect(
    host="localhost",
    user="root",
    passwd="",
    db="ecommerce_db"
)
cur = db.cursor(MySQLdb.cursors.DictCursor)

admin_email = "admin@gmail.com"
admin_password = "admin123"

cur.execute("SELECT id, email, password FROM users")
users = cur.fetchall()

print("Updating passwords...\n")

for user in users:
    if user['email'] == admin_email:
        hashed_password = generate_password_hash(admin_password)
        print(f"Admin email: {admin_email}, Password: {admin_password}")
    else:
        hashed_password = generate_password_hash(user['password'])
        print(f"User email: {user['email']} - password hashed")

    update_query = "UPDATE users SET password = %s WHERE id = %s"
    cur.execute(update_query, (hashed_password, user['id']))

db.commit()
print(f"\nHashed passwords for {len(users)} users successfully.")

cur.close()
db.close()
