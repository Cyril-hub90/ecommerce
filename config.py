class Config:
    SECRET_KEY = "supersecretkey"

    SQLALCHEMY_DATABASE_URI = "mysql+pymysql://root:@localhost/ecommerce_db"
    SQLALCHEMY_TRACK_MODIFICATIONS = False

    MYSQL_HOST = "localhost"
    MYSQL_USER = "root"
    MYSQL_PASSWORD = ""
    MYSQL_DB = "ecommerce_db"
    MYSQL_CURSORCLASS = "DictCursor"
