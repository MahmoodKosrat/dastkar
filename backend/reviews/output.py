"""What the review API returns: explicit allowlists, one per audience. Nothing is serialised by field list.

Public: the random reference, the rating, the text, the creation DATE (Asia/Baghdad), whether it was edited and the
verified-buyer marker. No name, initial, account or order identifier, purchase detail, moderation state or version.
The author's own payload adds their private state, the version their next request must send, the editing deadline,
the edits left and what they may do now. It is built only after ownership was established."""

from artisans.products import public_products
from artisans.shop import BAGHDAD

from .services import edit_states, under_report


def state_of(review):
    return "hidden" if review.hidden_at else "withdrawn" if review.withdrawn_at else "published"


def public_data(review):
    return {
        "ref": review.ref, "rating": review.rating, "body": review.body,
        "created_on": review.created_at.astimezone(BAGHDAD).date().isoformat(),
        "edited": review.edited_at is not None, "verified_buyer": True,
    }  # fmt: skip


def own_rows(reviews, now):
    """The author's payload for each of one Customer's reviews: two queries for the whole list, none per review."""
    reviews = list(reviews)
    states = edit_states(reviews, now)
    listed = set(public_products().filter(pk__in={r.product_id for r in reviews}).values_list("pk", flat=True))
    reported = under_report(r.pk for r in reviews if r.withdrawn_at and not r.hidden_at)  # one query; only those that could be republished
    return [_own(r, states[r.pk], r.product_id in listed, r.pk in reported) for r in reviews]


def own_data(review, now):
    return own_rows([review], now)[0]


def _own(review, edit, listed, reported=False):
    state = state_of(review)
    can = edit.can_edit
    actions = ["withdraw", *(["edit"] if can else [])] if state == "published" else ["republish"] if state == "withdrawn" and can and not reported else []
    return {
        "ref": review.ref, "product": review.product_id, "product_title": review.product.title,
        "rating": review.rating, "body": review.body, "created_at": review.created_at,
        "created_on": review.created_at.astimezone(BAGHDAD).date().isoformat(),
        "edited": review.edited_at is not None, "state": state,
        "hidden_reason": review.hidden_reason if state == "hidden" else "",
        "version": review.version, "publicly_visible": state == "published" and listed,
        "edit_until": edit.until if state != "hidden" else None,
        "edits_left": edit.left if state != "hidden" else 0, "actions": actions,
    }  # fmt: skip
