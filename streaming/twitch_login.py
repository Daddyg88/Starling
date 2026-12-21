"""Twitch login (opt-in, 0.96.242): follows, hype trains and the viewer count, which Twitch only gives to someone who is logged in.

How the login works (Twitch's "device code" way, made for programs on your own PC):
  1. Starling asks Twitch for a short code. It shows you the code and the address twitch.tv/activate.
  2. YOU open that page in your browser and type the code, and press Authorize. You never type a password into Starling, and Starling never sees it.
  3. Twitch gives Starling a token that can ONLY read: followers, hype train. (The viewer count needs no extra permission.) It cannot post, change
     anything, spend anything or read your email. It is saved on THIS PC only (data/twitch_login.json), is never put in a diagnostics zip,
     and is deleted when you switch the login off (Starling also tells Twitch to cancel it).

The Client ID is not a password. It is the name of the little app you registered at dev.twitch.tv, and it goes in the setting
'Twitch app Client ID' on your PC, not in the program files. Nothing here is sent anywhere except to Twitch itself.

Once logged in, every 30 seconds (3 small requests, no limit worries):
  * the stream: live or not and how many are watching (shown in the chat window)
  * your newest followers: each new one gets her thank-you (the first look is only a starting point)
  * the hype train: she says when one starts and each time it goes up a level

Plain Python with the network calls passed in, so it is all tested without Twitch.
"""
import json
import os
import threading
import time
import urllib.error
import urllib.parse
import urllib.request

from core.logger import get_logger
from streaming.events import StreamEvent, clean, whole

log = get_logger("twitch_login")

ID_HOST, API_HOST = "https://id.twitch.tv/oauth2/", "https://api.twitch.tv/helix/"
SCOPES = "moderator:read:followers channel:read:hype_train"       # read only, and only what is used
POLL_SECONDS = 30.0
REFRESH_BEFORE = 300.0           # a token is renewed when less than this many seconds are left
MAX_NAMED_FOLLOWERS = 3          # more new followers than this in one look are said as one line with a number


class HttpError(Exception):
    def __init__(self, status, message=""):
        super().__init__("Twitch answered %s %s" % (status, message))
        self.status, self.message = status, message


def _read(reply):
    try:
        return json.loads(reply.read().decode("utf-8", "replace") or "{}")
    except ValueError:
        return {}


def post_form(url, data, timeout=15):
    """POST form fields, return the parsed JSON. Raises HttpError (the tokens are never put in the message)."""
    body = urllib.parse.urlencode(data).encode("utf-8")
    request = urllib.request.Request(url, data=body, headers={"Content-Type": "application/x-www-form-urlencoded", "User-Agent": "Starling"})
    try:
        with urllib.request.urlopen(request, timeout=timeout) as reply:
            return _read(reply)
    except urllib.error.HTTPError as error:
        try:
            payload = json.loads(error.read().decode("utf-8", "replace") or "{}")
        except ValueError:
            payload = {}
        raise HttpError(error.code, str(payload.get("message") or "")) from None
    except urllib.error.URLError as error:
        raise OSError(str(getattr(error, "reason", "") or "no connection")) from None


def get_json(url, token, client_id, timeout=15):
    request = urllib.request.Request(url, headers={"Authorization": "Bearer " + token, "Client-Id": client_id, "User-Agent": "Starling"})
    try:
        with urllib.request.urlopen(request, timeout=timeout) as reply:
            return _read(reply)
    except urllib.error.HTTPError as error:
        raise HttpError(error.code, "") from None
    except urllib.error.URLError as error:
        raise OSError(str(getattr(error, "reason", "") or "no connection")) from None


# ---- the saved login ----
class TokenStore:
    def __init__(self, path):
        self.path = path

    def load(self):
        try:
            with open(self.path, encoding="utf-8") as handle:
                data = json.load(handle)
            return data if isinstance(data, dict) and data.get("refresh_token") else None
        except (OSError, ValueError):
            return None

    def save(self, data):
        try:
            with open(self.path, "w", encoding="utf-8") as handle:
                json.dump(data, handle)
            try:
                os.chmod(self.path, 0o600)
            except OSError:
                pass
        except OSError:
            log.warning("Could not save the Twitch login")

    def forget(self):
        try:
            os.remove(self.path)
        except OSError:
            pass


def tokens_from(reply, now, old=None):
    """A token answer -> what is saved (None when it has no token)."""
    if not reply.get("access_token"):
        return None
    saved = dict(old or {})
    saved.update({"access_token": reply["access_token"], "refresh_token": reply.get("refresh_token") or saved.get("refresh_token", ""),
                  "expires_at": now + float(reply.get("expires_in") or 3600)})
    return saved


# ---- parsing what Twitch says ----
def parse_streams(page):
    """Get Streams -> (live, viewers)."""
    items = (page or {}).get("data") or []
    if not items:
        return False, 0
    return True, whole(items[0].get("viewer_count"))


def parse_followers(page):
    """Get Channel Followers -> (total or None, [(followed_at, name)] newest first)."""
    total = (page or {}).get("total")
    found = []
    for item in (page or {}).get("data") or []:
        at = str(item.get("followed_at") or "")
        name = clean(item.get("user_name") or item.get("user_login"))
        if at:
            found.append((at, name))
    found.sort(reverse=True)
    return (whole(total) if total is not None else None), found


def parse_hype(page):
    """Get Hype Train Status -> (train id, level) of the running train, or ("", 0)."""
    data = (page or {}).get("data")
    if isinstance(data, list):
        data = data[0] if data else {}
    current = (data or {}).get("current") or {}
    if not current:
        return "", 0
    return str(current.get("id") or current.get("started_at") or "train"), whole(current.get("level"), 1)


def new_follows(found, last_at):
    """The followers newer than `last_at`, oldest first."""
    return [name for at, name in sorted(found) if at > last_at]


# ---- the whole thing ----
class TwitchExtras:
    def __init__(self, settings, store, on_event, on_info, on_text, post=post_form, get=get_json, clock=time.time, sleep=None):
        self.settings = settings
        self.store = store
        self.on_event, self.on_info, self.on_text = on_event, on_info, on_text
        self._post, self._get, self.clock = post, get, clock
        self._stop = threading.Event()
        self._sleep = sleep or (lambda seconds: self._stop.wait(seconds))
        self._thread = None
        self.flow = None                # {"device_code", "user_code", "uri", "interval", "until"} while waiting for you to approve
        self.tokens = None
        self.user_id = ""
        self.login_name = ""
        self.last_follow = None         # newest followed_at seen (None = no first look yet)
        self.train = ("", 0)

    def client_id(self):
        return str(self.settings.get("streaming.twitch_client_id", "") or "").strip()

    def enabled(self):
        return bool(self.settings.get("streaming.twitch_login", False)) and bool(self.client_id())

    def start(self):
        if self._thread is None:
            self._thread = threading.Thread(target=self._run, name="twitch-login", daemon=True)
            self._thread.start()

    def stop(self):
        self._stop.set()

    def _run(self):
        wait = 0.0
        while not self._stop.is_set():
            if wait:
                self._sleep(wait)
                if self._stop.is_set():
                    return
            try:
                wait = self.step()
            except HttpError as error:
                log.info("Twitch login problem: %s", error.status)
                self.on_text("Twitch login: Twitch said no (%s). Trying again soon." % error.status)
                wait = 120.0
            except OSError:
                wait = 60.0
            except Exception:
                log.exception("Twitch login failed")
                self.on_text("Twitch login hit a problem. See the log.")
                wait = 300.0

    # one round: returns how many seconds to wait
    def step(self):
        if not self.enabled():
            return self._switched_off()
        if self.tokens is None:
            self.tokens = self.store.load()
        if self.tokens is None:
            return self._login_step()
        self.flow = None
        if self.tokens.get("expires_at", 0) - self.clock() < REFRESH_BEFORE and not self._refresh():
            return 60.0
        try:
            self._poll()
        except HttpError as error:
            if error.status != 401:
                raise
            if not self._refresh(force=True):
                return 60.0
            self._poll()
        return POLL_SECONDS

    def _switched_off(self):
        """The switch is off (or the Client ID is gone): the saved login is forgotten and Twitch is told to cancel it."""
        had = self.tokens or self.store.load()
        if had:
            if self.client_id() and had.get("access_token"):
                try:
                    self._post(ID_HOST + "revoke", {"client_id": self.client_id(), "token": had["access_token"]})
                except Exception:
                    log.debug("ignored error (line 239)", exc_info=True)
                    pass
            self.store.forget()
            log.info("Twitch login switched off: the saved login was deleted")
        self.tokens, self.flow, self.user_id, self.last_follow = None, None, "", None
        self.on_text("")
        self.on_info("")
        return 5.0

    def _login_step(self):
        now = self.clock()
        if self.flow is None or now > self.flow["until"]:
            reply = self._post(ID_HOST + "device", {"client_id": self.client_id(), "scopes": SCOPES})
            self.flow = {"device_code": str(reply.get("device_code") or ""), "user_code": str(reply.get("user_code") or ""),
                         "uri": str(reply.get("verification_uri") or "https://www.twitch.tv/activate"),
                         "interval": max(3.0, float(reply.get("interval") or 5)), "until": now + float(reply.get("expires_in") or 600)}
            log.info("Twitch login started: waiting for you to approve it on twitch.tv/activate")
        flow = self.flow
        self.on_text("Twitch login: open twitch.tv/activate and type the code %s (it only lets her READ follows and hype trains)" % flow["user_code"])
        try:
            reply = self._post(ID_HOST + "token", {"client_id": self.client_id(), "scopes": SCOPES, "device_code": flow["device_code"],
                                                   "grant_type": "urn:ietf:params:oauth:grant-type:device_code"})
        except HttpError as error:
            if "pending" in error.message.lower():
                return flow["interval"]
            self.flow = None                                   # refused or expired: a new code next round
            self.on_text("Twitch login: that code did not work (%s). A new one is coming." % (error.message or error.status))
            return 10.0
        tokens = tokens_from(reply, self.clock())
        if tokens is None:
            return flow["interval"]
        self.tokens, self.flow = tokens, None
        self.store.save(tokens)
        self.on_text("Twitch login: connected")
        log.info("Twitch login approved")
        return 1.0

    def _refresh(self, force=False):
        try:
            reply = self._post(ID_HOST + "token", {"client_id": self.client_id(), "grant_type": "refresh_token",
                                                   "refresh_token": self.tokens.get("refresh_token", "")})
        except HttpError as error:
            if error.status in (400, 401):
                log.info("The saved Twitch login is no longer valid: starting again")
                self.store.forget()
                self.tokens, self.user_id = None, ""
                self.on_text("Twitch login: the old login ran out. A new code is coming.")
                return False
            raise
        tokens = tokens_from(reply, self.clock(), self.tokens)
        if tokens is None:
            return False
        self.tokens = tokens
        self.store.save(tokens)
        return True

    def _api(self, what, **params):
        url = API_HOST + what + ("?" + urllib.parse.urlencode(params) if params else "")
        return self._get(url, self.tokens["access_token"], self.client_id())

    def _poll(self):
        if not self.user_id:
            me = ((self._api("users") or {}).get("data") or [{}])[0]
            self.user_id, self.login_name = str(me.get("id") or ""), str(me.get("login") or "")
            if not self.user_id:
                return
            wanted = str(self.settings.get("streaming.twitch_channel", "") or "").strip().lower().lstrip("#")
            note = "connected as %s" % self.login_name
            if wanted and wanted != self.login_name.lower():
                note += " (but the chat channel is %s: log in as the channel's owner)" % wanted
            self.on_text("Twitch login: " + note)
        live, viewers = parse_streams(self._api("streams", user_id=self.user_id))
        self.on_info("Twitch: %d watching" % viewers if live else "")
        total, found = parse_followers(self._api("channels/followers", broadcaster_id=self.user_id, first=20))
        if found:
            if self.last_follow is None:
                self.last_follow = found[0][0]                            # the first look is only the starting point
            else:
                names = new_follows(found, self.last_follow)
                self.last_follow = max(self.last_follow, found[0][0])
                if len(names) > MAX_NAMED_FOLLOWERS:
                    self.on_event(StreamEvent("follow", "lots of people", len(names), "twitch"))
                else:
                    for name in names:
                        self.on_event(StreamEvent("follow", name, 1, "twitch"))
        elif total is not None and self.last_follow is None:
            self.last_follow = ""
        train_id, level = parse_hype(self._api("hypetrain/status", broadcaster_id=self.user_id))
        before_id, before_level = self.train
        self.train = (train_id, level)
        if train_id and (train_id != before_id or level > before_level):
            self.on_event(StreamEvent("hype", "", level, "twitch"))
