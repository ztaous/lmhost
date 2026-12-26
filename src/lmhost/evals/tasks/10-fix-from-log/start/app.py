import configparser

config = configparser.ConfigParser()
config.read("settings.ini")
timeout = config["network"].getint("timeout")
assert 1 <= timeout <= 60
print("ok")
