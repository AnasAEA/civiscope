"""The hosted worker runs with its own environment: the API's settings without the receipt key.
The worker never signs or reads receipts, and it refuses to start with the key."""


def as_worker(settings):
    return settings.model_copy(update={"receipt_signing_key": None})
