"""Stable account keys; names are labels and ambiguous legacy names grant nothing."""
import otp_users


def people() -> list[dict]:
    return [{"user_id": person["email"].strip().lower(), "name": person["name"], "email": person["email"],
             "role": person.get("role") if person.get("role") in otp_users.ROLES else "estimator"}
            for person in otp_users.load() if not person.get("disabled")]


def by_name(name: str) -> dict | None:
    matches = [person for person in people() if person["name"] == name]
    return matches[0] if len(matches) == 1 else None


def by_id(user_id: str) -> dict | None:
    return next((person for person in people() if person["user_id"] == user_id), None)


def user_id(user: dict) -> str:
    return user.get("on_behalf_of_id") or user.get("user_id") or ""


def same_actor(left: dict, right: dict) -> bool:
    if left.get("actor_kind") and right.get("actor_kind") and left["actor_kind"] != right["actor_kind"]:
        return False
    left_id, right_id = left.get("actor_id"), right.get("actor_id")
    if left_id and right_id:
        return (left_id, left.get("on_behalf_of_id", "")) == (right_id, right.get("on_behalf_of_id", ""))
    if bool(left_id) != bool(right_id):
        return False  # an unidentified historical name cannot prove account ownership
    return (left.get("by", left.get("actor", "")), left.get("on_behalf_of", "")) == (
        right.get("by", right.get("actor", "")), right.get("on_behalf_of", ""))
