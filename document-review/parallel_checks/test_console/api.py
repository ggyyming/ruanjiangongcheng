def can_submit(user, group):
    raise NotImplementedError("Patch can_submit in isolated tests.")


def can_read(user, work):
    raise NotImplementedError("Patch can_read in isolated tests.")


def can_review(user, work):
    raise NotImplementedError("Patch can_review in isolated tests.")


def audit(request, *, action, object_type, object_id, outcome):
    raise NotImplementedError("Patch audit in isolated tests.")
