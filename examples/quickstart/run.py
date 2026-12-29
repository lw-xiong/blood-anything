import app

for i in range(2000):
    app.clamp(i % 20, 0, 10)
print(app.clamp(7, 0, 5))
