"""Journal lines she used to ignore (0.96.284): fleet carrier money and fuel, squadron changes, Powerplay pay, taxis and community goals.

Each one updates what she knows; the ones that are worth hearing also speak (lines in voicepacks/default/more_facts.json, each can be turned off in
config/events.json). The field names come from the Journal Manual and the game's own lines; every field is read carefully because a missing one
must never stop her."""
import time

from core.event_bus import LOW, NORMAL
from events.base_event import BaseEvent
from events.carriers import nice_name


def _int(value):
    return int(value) if isinstance(value, (int, float)) and not isinstance(value, bool) else None


def _credits(value):
    number = _int(value)
    return "{:,}".format(number) if number is not None else "some"


def _mine(entry, state):
    """True when a carrier line is about YOUR fleet carrier (or she does not know which one is yours yet)."""
    mine = getattr(state, "fleet_carrier_id", None)
    other = entry.get("CarrierID")
    return mine is None or other is None or mine == other


def _carrier(state):
    return nice_name(getattr(state, "fleet_carrier_name", None)) or "your carrier"


# ---------------- fleet carrier ----------------
class CarrierDepositFuel(BaseEvent):
    name = "CarrierDepositFuel"
    priority = LOW
    summary = "Carrier tritium: {total} t"

    def handle(self, entry):
        total = _int(entry.get("Total"))
        return {"amount": _int(entry.get("Amount")) or 0, "total": total, "total_text": "{:,}".format(total) if total is not None else "an unknown amount"}

    def update_state(self, entry, state):
        total = _int(entry.get("Total"))
        if total is not None and _mine(entry, state):
            state.carrier_fuel = total

    def describe(self, data):
        return self.summary.format(total=data.get("total", "?"))


class CarrierBankTransfer(BaseEvent):
    name = "CarrierBankTransfer"
    priority = LOW
    summary = "Carrier bank: {balance_text} credits"

    def handle(self, entry):
        deposit, withdraw = _int(entry.get("Deposit")) or 0, _int(entry.get("Withdraw")) or 0
        balance = _int(entry.get("CarrierBalance"))
        return {"amount_text": _credits(deposit or withdraw), "direction": "in" if deposit else "out", "balance_text": _credits(balance), "carrier": "carrier"}

    def update_state(self, entry, state):
        balance = _int(entry.get("CarrierBalance"))
        if balance is not None and _mine(entry, state):
            state.carrier_balance = balance


class CarrierFinance(BaseEvent):
    name = "CarrierFinance"
    priority = LOW
    announce = False

    def update_state(self, entry, state):
        balance = _int(entry.get("CarrierBalance"))
        if balance is not None and _mine(entry, state):
            state.carrier_balance = balance


class CarrierDecommission(BaseEvent):
    name = "CarrierDecommission"
    priority = NORMAL
    summary = "Carrier being decommissioned"

    def handle(self, entry):
        when = _int(entry.get("ScrapTime"))
        days = max(1, round((when - time.time()) / 86400)) if when and when > time.time() else None
        return {"refund_text": _credits(entry.get("ScrapRefund")), "days": days if days is not None else "a few", "carrier": "the carrier"}

    def update_state(self, entry, state):
        if _mine(entry, state):
            state.carrier_scrapping = True


class CarrierCancelDecommission(BaseEvent):
    name = "CarrierCancelDecommission"
    priority = NORMAL
    summary = "Carrier decommission cancelled"

    def handle(self, entry):
        return {"carrier": "the carrier"}

    def update_state(self, entry, state):
        if _mine(entry, state):
            state.carrier_scrapping = False


class CarrierDockingPermission(BaseEvent):
    name = "CarrierDockingPermission"
    priority = LOW
    summary = "Carrier docking: {access}"

    def handle(self, entry):
        access = str(entry.get("DockingAccess") or "").lower()
        nice = {"all": "everyone", "none": "nobody", "friends": "friends only", "squadron": "your squadron only", "squadronfriends": "your squadron and friends"}.get(access, access or "changed")
        return {"access": nice, "notorious": "allowed" if entry.get("AllowNotorious") else "not allowed"}


class CarrierNameChanged(BaseEvent):
    name = "CarrierNameChanged"
    priority = LOW
    announce = False

    def update_state(self, entry, state):
        name = nice_name(entry.get("Name"))
        if name and _mine(entry, state):
            state.fleet_carrier_name = name


class CarrierTradeOrder(BaseEvent):
    name = "CarrierTradeOrder"
    priority = LOW
    announce = False


# ---------------- squadron ----------------
class _Squadron(BaseEvent):
    priority = NORMAL
    sets = None             # the new value of state.squadron: "name" = the line's squadron, None = leave it, "" = no squadron

    def handle(self, entry):
        return {"squadron": nice_name(entry.get("SquadronName")) or "the squadron"}

    def update_state(self, entry, state):
        if self.sets == "name":
            state.squadron = nice_name(entry.get("SquadronName")) or getattr(state, "squadron", None)
        elif self.sets == "":
            state.squadron = None


class SquadronCreated(_Squadron):
    name, sets, summary = "SquadronCreated", "name", "You created {squadron}"


class JoinedSquadron(_Squadron):
    name, sets, summary = "JoinedSquadron", "name", "You joined {squadron}"


class LeftSquadron(_Squadron):
    name, sets, summary = "LeftSquadron", "", "You left {squadron}"


class KickedFromSquadron(_Squadron):
    name, sets, summary = "KickedFromSquadron", "", "You were removed from {squadron}"


class DisbandedSquadron(_Squadron):
    name, sets, summary = "DisbandedSquadron", "", "{squadron} was disbanded"


class InvitedToSquadron(_Squadron):
    name, summary = "InvitedToSquadron", "You were invited to {squadron}"


class AppliedToSquadron(_Squadron):
    name, summary = "AppliedToSquadron", "You applied to {squadron}"
    announce = False


class SquadronPromotion(_Squadron):
    name, summary = "SquadronPromotion", "Promoted in {squadron}"


class SquadronDemotion(_Squadron):
    name, summary = "SquadronDemotion", "Demoted in {squadron}"


# ---------------- Powerplay pay ----------------
class PowerplaySalary(BaseEvent):
    name = "PowerplaySalary"
    priority = LOW
    summary = "Powerplay salary {amount_text}"

    def handle(self, entry):
        return {"amount_text": _credits(entry.get("Amount")), "power": str(entry.get("Power") or "your Power")}


class PowerplayFastTrack(BaseEvent):
    name = "PowerplayFastTrack"
    priority = LOW
    summary = "Powerplay fast track {cost_text}"

    def handle(self, entry):
        return {"cost_text": _credits(entry.get("Cost")), "power": str(entry.get("Power") or "your Power")}


class PowerplayVote(BaseEvent):
    name = "PowerplayVote"
    priority = LOW
    announce = False


class PowerplayVoucher(BaseEvent):
    name = "PowerplayVoucher"
    priority = LOW
    announce = False


# ---------------- Odyssey taxi and dropship ----------------
class _Ride(BaseEvent):
    priority = NORMAL

    def handle(self, entry):
        return {"cost_text": _credits(entry.get("Cost") if "Cost" in entry else entry.get("Refund")), "system": str(entry.get("DestinationSystem") or "somewhere")}


class BookTaxi(_Ride):
    name, summary = "BookTaxi", "Taxi booked to {system}"


class BookDropship(_Ride):
    name, summary = "BookDropship", "Dropship booked to {system}"


class CancelTaxi(_Ride):
    name, summary = "CancelTaxi", "Taxi cancelled"


class CancelDropship(_Ride):
    name, summary = "CancelDropship", "Dropship cancelled"


class DropshipDeploy(BaseEvent):
    name = "DropshipDeploy"
    priority = LOW
    announce = False


# ---------------- community goals ----------------
class CommunityGoal(BaseEvent):
    """The list of goals running, written when you log in and when you look at the board. She keeps your part of each one."""
    name = "CommunityGoal"
    priority = LOW
    announce = False

    def update_state(self, entry, state):
        goals = []
        for goal in entry.get("CurrentGoals") or []:
            if isinstance(goal, dict):
                goals.append({"title": str(goal.get("Title") or "a community goal"), "system": goal.get("SystemName"),
                              "contributed": _int(goal.get("PlayerContribution")) or 0, "tier": goal.get("TierReached"),
                              "complete": bool(goal.get("IsComplete")), "people": _int(goal.get("NumContributors"))})
        state.community_goals = goals


class CommunityGoalJoin(BaseEvent):
    name = "CommunityGoalJoin"
    priority = LOW
    summary = "Joined community goal {goal}"

    def handle(self, entry):
        return {"goal": str(entry.get("Name") or "a community goal"), "system": str(entry.get("System") or "its system")}


class CommunityGoalReward(BaseEvent):
    name = "CommunityGoalReward"
    priority = NORMAL
    summary = "Community goal reward {reward_text}"

    def handle(self, entry):
        return {"goal": str(entry.get("Name") or "the community goal"), "reward_text": _credits(entry.get("Reward"))}


class CommunityGoalDiscard(BaseEvent):
    name = "CommunityGoalDiscard"
    priority = LOW
    announce = False
