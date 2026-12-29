"""Compare a form only with the same question at the same response head."""


def head_id(review):
    return review["head"]["response"]["response_id"] if review["head"] else None


def group(ui, review):
    qid = review["request"]["request_id"]
    answers = ui.get("answers", {}).get(qid, {})
    if answers and ui.get("answer_heads", {}).get(qid) == head_id(review):
        return answers
    if review["head"]:
        return {a["item_id"]: a for a in review["head"]["response"]["answers"]}
    return {}


def form(saved):
    # Hold is a separate action, with no selected radio button.
    outcome = saved.get("outcome")
    choice = [
        None if outcome == "hold" else outcome,
        saved.get("option_id", saved.get("relation")),
    ]
    return choice, saved.get("memo", saved.get("heard", "")).strip()


def update(ui, review, item, choice, memo):
    key = review["request"]["request_id"] + "/" + item
    drafts = ui.setdefault("reply_input", {})
    if (choice, memo.strip()) == form(group(ui, review).get(item, {})):
        drafts.pop(key, None)
    else:
        drafts[key] = dict(choice=choice, memo=memo, head=head_id(review))


def prune(ui, reviews):
    drafts = ui.get("reply_input", {})
    if not drafts:
        return
    for review in reviews:
        q = review["request"]
        for item in q["items"]:
            k = item["item_id"]
            entry = drafts.get(q["request_id"] + "/" + k)
            if entry and "choice" in entry and entry.get("head") == head_id(review):
                update(ui, review, k, entry["choice"], entry["memo"])
