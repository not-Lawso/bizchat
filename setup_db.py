"""Create the sample business database (sales.db). Run once: python setup_db.py"""
import sqlite3

con = sqlite3.connect("sales.db")
con.executescript("""
DROP TABLE IF EXISTS orders; DROP TABLE IF EXISTS customers; DROP TABLE IF EXISTS products;

CREATE TABLE customers(id INTEGER PRIMARY KEY, name TEXT, city TEXT);
CREATE TABLE products(id INTEGER PRIMARY KEY, name TEXT, category TEXT, price REAL);
CREATE TABLE orders(id INTEGER PRIMARY KEY,
                    customer_id INTEGER REFERENCES customers(id),
                    product_id INTEGER REFERENCES products(id),
                    quantity INTEGER, order_date TEXT);

INSERT INTO customers VALUES
 (1,'Asha Traders','Bangalore'),(2,'Ravi Stores','Mumbai'),(3,'Delta Retail','Pune'),
 (4,'Kiran Enterprises','Bangalore'),(5,'Mehta & Sons','Mumbai'),(6,'Sunrise Office Supplies','Chennai');

INSERT INTO products VALUES
 (1,'Laptop','Electronics',55000),(2,'Office Chair','Furniture',7000),(3,'Printer','Electronics',12000),
 (4,'Desk','Furniture',15000),(5,'Monitor','Electronics',18000),(6,'Filing Cabinet','Furniture',9000);

INSERT INTO orders VALUES
 (1,1,1,2,'2026-10-05'),(2,2,2,10,'2026-10-12'),(3,1,3,1,'2026-11-02'),(4,3,1,1,'2026-11-15'),
 (5,4,5,4,'2026-09-20'),(6,5,4,3,'2026-09-28'),(7,6,2,15,'2026-10-18'),(8,2,1,3,'2026-10-25'),
 (9,4,6,2,'2026-11-05'),(10,5,3,2,'2026-11-10'),(11,6,5,1,'2026-11-20'),(12,3,4,2,'2026-11-22');
""")
con.commit()
con.close()
print("sales.db created")
