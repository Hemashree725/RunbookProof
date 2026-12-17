CREATE TABLE payments (id INTEGER PRIMARY KEY, customer TEXT, amount INTEGER, status TEXT);
INSERT INTO payments (customer, amount, status) VALUES
  ('Kavya', 1200, 'PAID'), ('Rohan', 560, 'STUCK'), ('Meera', 89, 'STUCK'),
  ('Imran', 4300, 'PAID'), ('Divya', 2750, 'STUCK'), ('Arjun', 640, 'REFUNDED');
CREATE TABLE users (id INTEGER PRIMARY KEY, name TEXT, locked INTEGER, failed_logins INTEGER);
INSERT INTO users (name, locked, failed_logins) VALUES ('asha', 1, 5), ('vikram', 0, 0), ('neha', 1, 6);
