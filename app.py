def handle(delivery, world, store):
    """EMERGENCY APP: the pipeline could not produce a checked app. It takes no action and moves no money."""
    return {"status": "handled", "summary": "emergency app: no action taken, a person must handle this"}
