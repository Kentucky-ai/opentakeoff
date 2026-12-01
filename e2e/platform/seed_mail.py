"""Put one fictional bid invitation into the local app's inbox, as a connected mailbox's sync would (mailboxes.sync.store_message)."""
import sys, time, uuid
sys.path.insert(0, "/home/user/prem-e2e/backend")
from mailboxes import sync
raw = (f"From: Pat Example <estimating@example-gc.test>\r\nTo: bids@example-sub.test\r\nSubject: Invitation to bid: Coyote Park Restrooms - bids due Dec 10\r\n"
       f"Message-ID: <{uuid.uuid4().hex}@example-gc.test>\r\nDate: Tue, 24 Nov 2026 09:00:00 -0600\r\nContent-Type: text/plain; charset=utf-8\r\n\r\n"
       "You are invited to bid the Coyote Park restroom and cabin project (project X2534). Scope: painting, FRP wall panels and\r\n"
       "gypsum board per the specifications. Bids are due December 10, 2026 at 2:00 PM. A pre-bid walk is December 2 at 10 AM.\r\n"
       "Plans and specs are on our portal. Please confirm whether you will bid.\r\n\r\nPat Example, Example GC\r\n").encode()
mid = sync.store_message({"provider": "imap", "id": "mbx_e2e"}, {"id": uuid.uuid4().hex, "received_at": time.strftime("%Y-%m-%dT%H:%M:%SZ", time.gmtime())}, raw)
print(mid)
