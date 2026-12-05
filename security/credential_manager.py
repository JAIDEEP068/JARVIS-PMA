import keyring

SERVICE = "jarvis.omniroute"
USERNAME = "api_key"


class CredentialManager:
    def get_api_key(self):
        return keyring.get_password(SERVICE, USERNAME)

    def set_api_key(self, key):
        if key:
            keyring.set_password(SERVICE, USERNAME, key)
        else:
            try:
                keyring.delete_password(SERVICE, USERNAME)
            except Exception:
                pass

    def delete_api_key(self):
        try:
            keyring.delete_password(SERVICE, USERNAME)
        except Exception:
            pass
