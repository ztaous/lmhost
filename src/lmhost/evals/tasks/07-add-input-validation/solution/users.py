def make_user(name, age):
    if not isinstance(name, str) or not name.strip():
        raise ValueError("name must not be empty")
    if not isinstance(age, int) or isinstance(age, bool) or not 0 <= age <= 150:
        raise ValueError("age must be an int from 0 to 150")
    return {"name": name.strip(), "age": age}
