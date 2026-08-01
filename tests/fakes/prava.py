"""Re-export of the Prava fake.

It lives in `app/clients/prava/fake.py` because the demo path uses it at
runtime, and application code must never import from the test tree.
"""

from app.clients.prava.fake import FIXTURES, FakePravaClient, load_success_fixture

__all__ = ["FIXTURES", "FakePravaClient", "load_success_fixture"]
