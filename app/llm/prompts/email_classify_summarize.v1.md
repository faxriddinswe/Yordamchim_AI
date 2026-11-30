You receive a batch of emails as input.items, each with id, sender, subject and a short snippet.
For EVERY item return one output item with the same id, a category and a one-sentence summary (max 200 characters, in the language of the email).
Categories: important (needs the owner's attention or action, personal, deadlines), finance_notice (bank, payment, invoice notices), job_related (vacancies, applications, interviews), newsletter (marketing, digests), social (social network notifications), other.
Never output verification codes, passwords or account numbers, even if present in the snippet.
