"""Built-in realistic E-Commerce sample SQLite database for instant demo."""

from __future__ import annotations

import sqlite3


def create_sample_ecommerce_db(conn: sqlite3.Connection) -> None:
    """Populate `conn` with a normalized 4-table E-Commerce analytics database."""
    conn.executescript(
        """
        DROP TABLE IF EXISTS order_items;
        DROP TABLE IF EXISTS orders;
        DROP TABLE IF EXISTS products;
        DROP TABLE IF EXISTS customers;

        CREATE TABLE customers (
            customer_id INTEGER PRIMARY KEY,
            full_name TEXT NOT NULL,
            email TEXT NOT NULL UNIQUE,
            city TEXT NOT NULL,
            segment TEXT NOT NULL,
            signup_date TEXT NOT NULL
        );

        CREATE TABLE products (
            product_id INTEGER PRIMARY KEY,
            product_name TEXT NOT NULL,
            category TEXT NOT NULL,
            unit_price REAL NOT NULL,
            stock_qty INTEGER NOT NULL
        );

        CREATE TABLE orders (
            order_id INTEGER PRIMARY KEY,
            customer_id INTEGER NOT NULL,
            order_date TEXT NOT NULL,
            status TEXT NOT NULL,
            payment_method TEXT NOT NULL,
            total_amount REAL NOT NULL,
            FOREIGN KEY (customer_id) REFERENCES customers(customer_id)
        );

        CREATE TABLE order_items (
            item_id INTEGER PRIMARY KEY,
            order_id INTEGER NOT NULL,
            product_id INTEGER NOT NULL,
            quantity INTEGER NOT NULL,
            line_total REAL NOT NULL,
            FOREIGN KEY (order_id) REFERENCES orders(order_id),
            FOREIGN KEY (product_id) REFERENCES products(product_id)
        );
        """
    )

    customers = [
        (1, "Aarav Sharma", "aarav.sharma@example.com", "Bengaluru", "Enterprise", "2025-01-14"),
        (2, "Priya Nair", "priya.nair@example.com", "Mumbai", "Pro", "2025-02-08"),
        (3, "Rohan Verma", "rohan.verma@example.com", "Delhi", "Starter", "2025-03-19"),
        (4, "Ananya Iyer", "ananya.iyer@example.com", "Hyderabad", "Enterprise", "2025-04-03"),
        (5, "Kabir Mehta", "kabir.mehta@example.com", "Pune", "Pro", "2025-05-11"),
        (6, "Sneha Kulkarni", "sneha.k@example.com", "Bengaluru", "Pro", "2025-06-22"),
        (7, "Vikram Joshi", "vikram.j@example.com", "Chennai", "Starter", "2025-07-09"),
        (8, "Meera Krishnan", "meera.k@example.com", "Mumbai", "Enterprise", "2025-08-15"),
    ]
    conn.executemany(
        "INSERT INTO customers VALUES (?, ?, ?, ?, ?, ?)",
        customers,
    )

    products = [
        (101, "CloudSync Pro License", "Software", 199.0, 500),
        (102, "Noise-Canceling Studio Headset", "Electronics", 149.0, 84),
        (103, "Mechanical Dev Keyboard", "Electronics", 119.0, 120),
        (104, "AI Analytics Add-on", "Software", 299.0, 350),
        (105, "Ergonomic Laptop Stand", "Accessories", 49.0, 210),
        (106, "USB-C 4K Docking Hub", "Accessories", 89.0, 95),
        (107, "Data Warehouse Connector", "Software", 399.0, 180),
        (108, "UltraWide 34 Monitor", "Electronics", 449.0, 32),
    ]
    conn.executemany(
        "INSERT INTO products VALUES (?, ?, ?, ?, ?)",
        products,
    )

    orders = [
        (1001, 1, "2025-09-02", "Completed", "Card", 698.0),
        (1002, 2, "2025-09-14", "Completed", "UPI", 268.0),
        (1003, 4, "2025-09-27", "Completed", "Wire", 848.0),
        (1004, 3, "2025-10-05", "Cancelled", "UPI", 119.0),
        (1005, 5, "2025-10-18", "Completed", "Card", 449.0),
        (1006, 6, "2025-10-29", "Completed", "Card", 388.0),
        (1007, 1, "2025-11-04", "Completed", "Wire", 598.0),
        (1008, 8, "2025-11-16", "Completed", "Wire", 1045.0),
        (1009, 7, "2025-11-24", "Pending", "UPI", 138.0),
        (1010, 2, "2025-12-03", "Completed", "Card", 299.0),
        (1011, 4, "2025-12-11", "Completed", "Wire", 798.0),
        (1012, 6, "2025-12-19", "Completed", "UPI", 238.0),
        (1013, 8, "2026-01-08", "Completed", "Card", 568.0),
        (1014, 5, "2026-01-21", "Completed", "UPI", 199.0),
    ]
    conn.executemany(
        "INSERT INTO orders VALUES (?, ?, ?, ?, ?, ?)",
        orders,
    )

    order_items = [
        (1, 1001, 104, 1, 299.0),
        (2, 1001, 107, 1, 399.0),
        (3, 1002, 102, 1, 149.0),
        (4, 1002, 103, 1, 119.0),
        (5, 1003, 107, 1, 399.0),
        (6, 1003, 108, 1, 449.0),
        (7, 1004, 103, 1, 119.0),
        (8, 1005, 108, 1, 449.0),
        (9, 1006, 104, 1, 299.0),
        (10, 1006, 106, 1, 89.0),
        (11, 1007, 104, 2, 598.0),
        (12, 1008, 107, 2, 798.0),
        (13, 1008, 102, 1, 149.0),
        (14, 1008, 105, 2, 98.0),
        (15, 1009, 105, 1, 49.0),
        (16, 1009, 106, 1, 89.0),
        (17, 1010, 104, 1, 299.0),
        (18, 1011, 107, 2, 798.0),
        (19, 1012, 103, 2, 238.0),
        (20, 1013, 108, 1, 449.0),
        (21, 1013, 103, 1, 119.0),
        (22, 1014, 101, 1, 199.0),
    ]
    conn.executemany(
        "INSERT INTO order_items VALUES (?, ?, ?, ?, ?)",
        order_items,
    )
    conn.commit()
