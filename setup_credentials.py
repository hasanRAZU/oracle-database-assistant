
import keyring
from getpass import getpass

import config

SERVICE_NAME = "OracleDatabaseAssistant"

password = getpass("Enter your Oracle DEV password: ")

if not password:
    print("Password cannot be empty.")
else:
    keyring.set_password(
        SERVICE_NAME,
        config.DB_USER,
        password
    )

    print("Oracle password saved securely in Windows Credential Manager.")
