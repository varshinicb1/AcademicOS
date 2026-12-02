# UPI fee payment without a gateway (FEE-UPI-1)

Code: `operations/upi.py`, `upi_routes.py`, `integrations/payments.py`; tests: `tests/test_upi.py`.

## How it works
1. The office sets the school's own UPI address and account name (`PUT /api/v1/fees/upi-settings`). Until it does,
   the feature is off and a parent gets "not switched on".
2. A linked parent picks a fee and an amount (never more than is still owed, counting claims already waiting) and gets a
   `upi://pay?...` link with the school's address, the amount and a reference (`AOS...`). Their UPI app pays the
   school **directly**.
3. The parent reports "I paid" with the bank's UPI reference (UTR). That is a **claim**, not a payment.
4. The office checks its bank statement and confirms: the payment is recorded through the ordinary path (UPI, the UTR as
   its reference, the next receipt number, the parents told). A claim confirms once, and one UTR cannot confirm two claims.
   The office can reject with a reason.

## What it does not do
- AcademicOS never touches or sees the money, and cannot know it arrived. Claims are only as good as the office's check.
- No automatic confirmation, no refunds, no part-payment tracking beyond the ordinary receipts.
- **No gateway.** The owner has not chosen one (decision log: no online payments until then). `integrations/payments.py`
  defines `PaymentGateway` and a `NullGateway`; a chosen gateway's adapter would verify its signed webhook and confirm an
  intent as the office does. That needs the owner's contract and credentials, and a compliance review.
- A QR image is not built. The office screen (`/school/upi`) and the parent's Fees tab (`GET /api/v1/children/{id}/fees/upi`
  says whether UPI is on and lists the child's payments) are built; the parent sees a Pay by UPI button only when the school has switched UPI on.
- Whether collecting through a school's own UPI address needs anything of the school beyond its bank account: the
  school's bank and counsel, not this product.
