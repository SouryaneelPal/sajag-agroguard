"""SMS goes through one interface. Use the Mock today; write a real modem
class (AT commands over serial) later and nothing else has to change."""

class BaseSMSGateway:
    def send(self, to, body): raise NotImplementedError

class MockSMSGateway(BaseSMSGateway):
    def __init__(self): self.sent = []
    def send(self, to, body):
        self.sent.append((to, body))
        return True

def normalise(number): return "".join(c for c in number if c.isdigit() or c == "+")

def interpret_reply(sender, text, whitelist):
    """Returns 'approve', 'kvk' or 'ignored'. Unknown senders are ignored."""
    if normalise(sender) not in {normalise(n) for n in whitelist}:
        return "ignored"
    return {"1": "approve", "2": "kvk"}.get(text.strip(), "ignored")
