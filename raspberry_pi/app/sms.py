"""SMS goes through one interface. Use the Mock today; write a real modem
class (AT commands over serial) later and nothing else has to change."""

class BaseSMSGateway:
    def send(self, to_number, body): raise NotImplementedError

class MockSMSGateway(BaseSMSGateway):
    def __init__(self): self.sent = []
    def send(self, to_number, body):
        self.sent.append((to_number, body))
        return True

def normalise(number): return "".join(character for character in number if character.isdigit() or character == "+")

def interpret_reply(sender, text, whitelist):
    """Returns 'approve', 'kvk' or 'ignored'. Unknown senders are ignored."""
    if normalise(sender) not in {normalise(whitelisted_number) for whitelisted_number in whitelist}:
        return "ignored"
    return {"1": "approve", "2": "kvk"}.get(text.strip(), "ignored")
