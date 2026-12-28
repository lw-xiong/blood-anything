import app

for i in range(2000):
    app.slugify(f"  Hello World {i}  ")
print(app.slugify("Hello World"), app.repeat("ab", 3), app.clamp(7, 0, 5))
