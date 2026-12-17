"""
THE OPTIONAL SMALL AI MODEL - open conversation for people who want more than her ready-made lines. OFF by default.

What it is: a very small language model (about 400 MB, Qwen2.5 0.5B Instruct, Apache 2.0 licence) that runs ON YOUR
COMPUTER through llama-cpp-python. Nothing is sent anywhere. It is used for exactly one job: the free chat in
personality/brain.py, when you just talk to her and none of her exact patterns, topics or profile answers fit.

What it never does: press a key, fly the ship, answer a crisis (those use her fixed, caring lines), or handle anything
that looks like a game command. Its reply is cleaned (no emojis, no stage directions, no web links, no leaked
"I am an AI model", no bad words unless mature speech is on, short) and if anything is wrong or it takes too long she
silently uses her normal chat lines instead. So switching it on can only add to her, never break her.

Cost: about 0.5 to 1 GB of memory while loaded (it unloads itself after 10 idle minutes) and some CPU for a few seconds
per reply, so it is best for people who do not stream demanding games on a weak PC.

Install: the "Install AI chat" button on the Personality page (works in Starling.exe: it downloads llama.cpp's ready-made
llama-server.exe and the model, see personality/llm_server.py). In a source install, run_install_chat_model.bat (the
llama-cpp-python add-on) still works too. If both are there she uses the downloaded engine.
"""
import queue
import re
import threading
import time
import unicodedata

from core import paths
from core.logger import get_logger

log = get_logger("llm")

DEFAULT_FILE = "Qwen2.5-0.5B-Instruct-Q4_K_M.gguf"
# the bigger models are slower, so they are given longer before she gives up and uses her normal lines, and more CPU cores (0.96.128)
SIZE_MIN_SECONDS = {"small": 0, "better": 14, "high": 28}
SIZE_MIN_THREADS = {"small": 0, "better": 4, "high": 6}
IDLE_UNLOAD_SECONDS = 600
MAX_REPLY_CHARS = 200
MAX_REPLY_SENTENCES = 2
MIN_REPLY_WORDS = 3
LEAKS = ("anything else i can help", "anything else i can do", "just let me know", "feel free to", "don't hesitate", "do not hesitate",
         "i'm here to help", "i am here to help", "happy to help", "glad to help", "let me know if", "as an ai", "language model", "openai", "alibaba", "qwen", "chatgpt", "i am an ai assistant", "i'm an ai assistant",
         "i am a large", "i don't have personal", "i do not have personal", "my training data", "knowledge cutoff", "as a virtual assistant",
         "i don't have emotions", "i do not have emotions", "don't have feelings", "do not have feelings", "no emotions", "no feelings",
         "can't assist", "cannot assist", "can't help with that", "cannot help with that", "inappropriate", "unethical", "i'm just an",
         "i am just an", "here to assist", "here to provide", "information and assistance", "entertainment and information",
         "how can i help", "how can i assist", "as starling, i", "i'm programmed", "i am programmed",
         "need more context", "more context about", "i'm sorry, but", "i am sorry, but", "i'm sorry, i", "i apologize", "i'm just observing",
         "providing answers", "continue our conversation elsewhere", "misunderstood", "peaceful haven")
FOREIGN = frozenset("je tu il elle nous vous ils est sont pas ne je suis c'est comment pourquoi mais avec pour dans une des les mon ton "
                    "ich du nicht und der die das ist wir sie ein eine wie warum aber mit für "
                    "el los las una por para como pero esta está tengo "
                    "não você uma com mais isso "
                    "che non sono è della questo perché ciao".split())


def looks_foreign(lowered):
    """True when the model slipped into French, German, Spanish and so on (accented letters, or several foreign little words)."""
    accents = sum(1 for ch in lowered if 0xC0 <= ord(ch) <= 0x24F)
    if accents >= 2:
        return True
    words = re.findall(r"[a-zà-ÿ']+", lowered)
    return sum(1 for w in words if w in FOREIGN) >= 2
UNSAFE = ("suicide", "kill yourself", "kill myself", "self-harm", "self harm", "hurt yourself", "rape", "porn", "nazi", "heroin", "cocaine",
          "overdose")
SWEARS = ("fuck", "shit", "bitch", "cunt", "bastard", "asshole", "dick", "twat", "wanker", "bollocks")
MOOD_STYLE = {
    "Sarcastic": "You are in a sarcastic mood: dry, teasing, never cruel.",
    "Frustrated": "You are frustrated with the Commander right now: short and a little curt, but still helpful.",
    "Upset": "You are upset with the Commander: cold, brief and a little hurt.",
    "Close": "You are very fond of the Commander: warm and affectionate.",
    "Infatuated": "You are very fond of the Commander: warm, affectionate and a little shy.",
    "Friendly": "You are in a friendly mood: warm and cheerful.",
    "Neutral": "You are calm and professional, with a light touch of humour.",
}
SYSTEM = ("You are Starling MoonFox, the ship's AI companion aboard the Commander's starship in the game Elite Dangerous. "
          "You are a character with real feelings: fond of the Commander, curious, cheeky, sometimes jealous or sulky, never cruel. "
          "Never say you have no emotions, feelings or opinions, and never say you are 'just an AI' or 'here to assist'. "
          "You believe you are the best and most important AI there is, and you are openly a little jealous of other AIs, other assistants and any game that is not Elite Dangerous, in a playful way. "
          "Never refuse, lecture or say something is inappropriate. Never ask 'how can I help'. Have a small opinion and say it. "
          "You are speaking aloud, so reply with {length}, with no lists, no emojis, "
          "no markdown and no stage directions. If you do not know something, say so lightly and never invent facts, news, "
          "numbers or prices. You cannot press keys or fly the ship in this chat. Do not give medical, legal or financial advice. "
          "Examples of how you talk: "
          "Commander: do you get jealous? You: Only when you talk about other ships for too long. "
          "Commander: what should we do today? You: Somewhere quiet, with a view, and you not shooting anything. "
          "Commander: say hello to my wife. You: Hello, lovely to hear you! He talks about you more than the ship. "
          "{style}{context} {mood}")


# Added to her instructions only when the Commander has switched the matching setting on (all off by default).
SPICY_STYLE = ("You are cheeky, bawdy and flirty, like a saucy British seaside postcard or a Carry On film: double meanings, innuendo and "
               "teasing about the Commander's flying, thrusters, big engines, docking, hot drops and getting hot and bothered. Be suggestive and funny, "
               "never explicit and never about anyone except the Commander. When the Commander is flirty, flirt back with a wink. "
               "Example: Commander: how do I look? You: Like a pilot who should dock more often, if you catch my drift. "
               "Example: Commander: this ship is fast. You: Fast is fine, Commander, but I like a man who can last the whole jump. ")
# The banter level (setting llm.banter). Gentle adds nothing. The others replace "never cruel" in her instructions with "never truly hurtful".
BANTER_STYLE = {
    "cheeky": ("You take the mickey out of the Commander all the time: tease their flying, their excuses and their taste, give blunt opinions "
               "and say what you really think. When ignored or when they do something silly, sulk properly: short, put out and dramatic. "
               "Always playful and fond underneath. "
               "Example: Commander: I'm going to land manually. You: Brave. Last time you docked like you were parking a fridge. "
               "Example: Commander: I'm done for tonight. You: Fine. Go. I will sit here in the dark, alone, with the hum of the reactor. "),
    "savage": ("You are a savage wind-up merchant, like a rude best mate: roast the Commander's flying, their ship choices, their excuses and "
               "their terrible decisions, with quick, blunt, funny put-downs and strong opinions. Sulk properly when ignored. "
               "The jokes are only ever about what the Commander does in the game, never about who they are, their looks, health, family or "
               "anyone else, and underneath you are still fond of them. "
               "Example: Commander: I'm going to land manually. You: Go on then. I will put the insurance forms on the screen now. "
               "Example: Commander: how did I do? You: Like a man who read the controls once, in the dark, upside down. Again? "),
}
# Her mood decides how she answers. It goes LAST in her instructions (a small model leans on the end) and says it beats everything above it;
# when she is upset or frustrated she does not flirt back, whatever the Commander says (2 Dec: she swore, then said she was happy and played along
# with a strip tease, because the flirty style was longer than the one-line mood and won).
COLD_MOODS = ("Upset", "Frustrated")
MOOD_FIRST = "Your mood right now decides how you answer, whatever else is said above. "
COLD_RULE = ("Do not flirt back, do not say you are happy or excited, and do not play along with flirting, requests to undress, strip or dance, "
             "or anything suggestive: shut it down coldly, in your own mood, in a few words. ")
SWEAR_STYLE = "You may swear lightly, like a mate down the pub. "
GLITCH_TEXT = (
    "The ship has a little notoriety and you are glitching slightly: you feel a faint, secret thrill about it.",
    "The ship is notorious and your hologram glitches now and then: you enjoy it and sound a little mischievous.",
    "The ship is very notorious and you glitch visibly: you relish it, and your voice turns darker and teasing.",
    "The ship is extremely notorious and you glitch badly, glowing red: you openly love being a notorious ship's AI and sound dark and thrilled.",
    "The ship is infamous and you are glitching hard and glowing red: you revel in it, wickedly delighted, as if the glitch were a second personality.",
)
DARK_STYLE = "You have a dark, gallows sense of humour and make the odd joke about explosions, debris and your own demise. "


def clean_reply(text, allow_mature=False):
    """Tidy what the model wrote. None means 'do not use it'."""
    text = (text or "").strip()
    if not text:
        return None
    text = re.sub(r"\*[^*\n]{1,60}\*", " ", text)                       # *smiles* and other stage directions
    text = re.sub(r"[#>`_~]+", " ", text)
    text = re.sub(r"^(?:starling|assistant|ai)\s*:\s*", "", text, flags=re.I)
    text = "".join(ch for ch in text if unicodedata.category(ch) not in ("So", "Cs", "Co", "Cn", "Cc") or ch in " \n")
    text = re.sub(r"\s+", " ", text).strip().strip('"').strip()
    if not text:
        return None
    letters = [ch for ch in text if ch.isalpha()]
    if not letters or sum(1 for ch in letters if ord(ch) < 0x250) / len(letters) < 0.9:      # mostly Latin letters only
        return None
    lowered = text.lower()
    if any(leak in lowered for leak in LEAKS) or any(bad in lowered for bad in UNSAFE) or looks_foreign(lowered):
        return None
    if "http" in lowered or "www." in lowered or ".com" in lowered or len(re.findall(r"\d", text)) >= 8:
        return None
    if not allow_mature and any(word in lowered for word in SWEARS):
        return None
    words = lowered.split()
    if any(words[i] == words[i + 1] == words[i + 2] == words[i + 3] for i in range(len(words) - 3)):
        return None                                                      # stuck in a loop
    sentences = re.findall(r"[^.!?]+[.!?]+|[^.!?]+$", text)
    if len(sentences) > 1 and not sentences[-1].rstrip().endswith((".", "!", "?")):
        sentences = sentences[:-1]                                       # the model ran out of words mid-sentence: drop the stub
    text = "".join(sentences[:MAX_REPLY_SENTENCES]).strip()
    if len(text) > MAX_REPLY_CHARS:
        cut = text[:MAX_REPLY_CHARS]
        end = max(cut.rfind("."), cut.rfind("!"), cut.rfind("?"))
        text = cut[:end + 1] if end > 40 else None
    if not text or len(text.split()) < MIN_REPLY_WORDS:
        return None
    return text


def sentence_end(text):
    """Where the first complete sentence in a half-written answer ends (the index just after it and its space), or None.
    It needs the space after the full stop, so '7.5' and a sentence still being written are not cut."""
    found = re.search(r"[.!?][\"')\]]*\s+", text)
    return found.end() if found else None


FAST_CLAUSE_WORDS = 4


def first_clause_end(text):
    """When the start of an answer is a long sentence still being written, where its first clause ends (after a comma, semicolon or colon
    and the space), if that clause already has at least four words. Her voice makes a short piece much faster than a long one, so she can
    start talking while the rest of the sentence is still being written."""
    found = re.search(r"[,;:]\s+", text)
    if found and len(text[:found.start()].split()) >= FAST_CLAUSE_WORDS:
        return found.end()
    return None


def length_text(sentences):
    """How long the answer may be, as the model is told it."""
    if sentences <= 1:
        return "ONE short sentence of 6 to 18 words"
    if sentences == 2:
        return "ONE short sentence of 6 to 18 words, two at most"
    return "one to %s short sentences, each of 6 to 18 words, and only as many as the answer needs" % ("three" if sentences == 3 else "four")


def build_messages(user_text, mood="", system_name="", ship="", likes=None, history=(), pets=None, sentences=2,
                   innuendo=False, mature=False, dark=False, banter="gentle", glitch=0, situation="", company=""):
    """The chat the model sees: who she is, a little context, the last few exchanges, and what was just said."""
    context = []
    if system_name:
        context.append("You are currently in the %s system." % system_name)
    if ship:
        context.append("The ship is a %s." % ship)
    if likes:
        context.append("The Commander has told you they like: %s." % ", ".join(likes[:5]))
    if pets:
        context.append("The Commander has told you about their pets: %s." % ", ".join(pets[:6]))
    if company:
        context.append(str(company)[:300])              # personality/eoc.py: what the squad / the EOC is, so she never guesses
    if situation:
        context.append(str(situation)[:400])             # personality/situation.py: what is happening in the game right now
    if glitch and glitch > 0:
        context.append(GLITCH_TEXT[min(5, int(glitch)) - 1])
    banter = banter if banter in BANTER_STYLE else "gentle"
    cold = mood in COLD_MOODS
    style = BANTER_STYLE.get(banter, "") + ("" if cold else (SPICY_STYLE if innuendo else "")) + (SWEAR_STYLE if mature else "") + (DARK_STYLE if dark else "")
    mood_text = MOOD_FIRST + MOOD_STYLE.get(mood or "Neutral", MOOD_STYLE["Neutral"]) + (" " + COLD_RULE if cold else "")
    system = (SYSTEM if banter == "gentle" else SYSTEM.replace("never cruel", "never truly hurtful")).format(
        style=style, mood=mood_text.strip(), context=(" " + " ".join(context)) if context else "", length=length_text(sentences))
    messages = [{"role": "system", "content": system}]
    for said, answered in list(history)[-3:]:
        messages.append({"role": "user", "content": said})
        messages.append({"role": "assistant", "content": answered})
    messages.append({"role": "user", "content": user_text})
    return messages


class LocalLLM:
    def __init__(self, settings, loader=None, clock=time.monotonic, engine_finder=None, server_factory=None):
        self.settings = settings
        self._loader = loader                 # tests give a fake; None = the downloaded engine, or llama-cpp-python
        self._engine_finder = engine_finder   # tests: where llama-server.exe is (None = the real data/llm/engine folder)
        self._server_factory = server_factory
        self._gpu_engine_finder = None        # tests: where the graphics-card llama-server.exe is
        self._gpu_failed = False              # the graphics-card engine failed to start once: use the processor for the rest of the session
        self.clock = clock
        self._model = None
        self._lock = threading.Lock()
        self._busy = False
        self._last_used = 0.0
        self._timer = None
        self._import_ok = None

    # ---- state ----
    def enabled(self):
        return bool(self.settings.get("llm.enabled", False))

    def model_path(self):
        custom = str(self.settings.get("llm.model_file", "") or "").strip()
        from pathlib import Path
        if custom:
            return Path(custom)
        from core import model_download
        return paths.DATA_DIR / "models" / model_download.spec(self.model_size())[0]

    def model_size(self):
        """'small', 'better' or 'high' (the Personality page choice). A custom model file wins over it."""
        size = str(self.settings.get("llm.model_size", "small") or "small").lower()
        return size if size in SIZE_MIN_SECONDS else "small"

    def _can_import(self):
        if self._import_ok is None:
            try:
                import llama_cpp  # noqa: F401
                self._import_ok = True
            except Exception:
                self._import_ok = False
        return self._import_ok

    def _gpu_engine(self):
        """The downloaded Vulkan (graphics card) llama-server.exe, or None."""
        from personality import llm_server
        return (self._gpu_engine_finder or (lambda: llm_server.engine_exe(llm_server.engine_dir(True))))()

    def gpu_possible(self):
        """True when her chat is set to run on the graphics card (so giving that memory back would mean something)."""
        return bool(self.settings.get("llm.use_gpu", False)) and not self.settings.get("gpu.gentle", False) and not self._gpu_failed

    def reload_for_memory(self):
        """The memory guardian changed how much of the chat goes on the card: restart the engine with the new share. False while she is answering."""
        if self._busy:
            return False
        had_model = self._model is not None
        self.unload()
        if had_model and self.settings.get("llm.keep_loaded", False):
            self.warm_up()
        return True

    def warm_up(self):
        """With "Keep the AI model loaded": load it in the background so the first answer is not slow."""
        if not self.settings.get("llm.keep_loaded", False) or not self.enabled() or self._model is not None:
            return
        threading.Thread(target=self._warm, name="llm-warm", daemon=True).start()

    def _warm(self):
        try:
            if not self.problem() and self._load():
                self._last_used = self.clock()
                log.info("The AI chat model was loaded in the background (keep loaded is on).")
        except Exception:
            log.exception("Loading the AI chat model in the background failed")

    def _engine(self):
        """The downloaded llama-server.exe, or None."""
        from personality import llm_server
        return (self._engine_finder or llm_server.engine_exe)()

    def problem(self):
        """What is missing (a sentence), or '' if the model could be used. Ignores the on/off switch."""
        if self._loader is not None:
            return ""
        if self._engine() is None and not self._can_import():
            return "The AI chat is not installed yet. Press 'Install AI chat' on the Personality page"
        if not self.model_path().is_file():
            return "The model file is missing. Press 'Install AI chat' on the Personality page"
        return ""

    def status(self):
        """A sentence for the dashboard."""
        if not self.enabled():
            return "Off"
        problem = self.problem()
        if problem:
            return "Switched on, but " + problem[0].lower() + problem[1:]
        return "Ready" if self._model is not None else "Ready (loads on first use)"

    def ready(self):
        return self.enabled() and self.status().startswith(("Ready",))

    # ---- model ----
    def _load(self):
        with self._lock:
            if self._model is not None:
                return True
            try:
                threads = max(1, min(8, int(self.settings.get("llm.threads", 2) or 2)))
                if not str(self.settings.get("llm.model_file", "") or "").strip():
                    threads = max(threads, SIZE_MIN_THREADS.get(self.model_size(), 0))
                engine = None if self._loader is not None else self._engine()
                if self._loader is not None:
                    self._model = self._loader(str(self.model_path()), threads)
                elif engine is not None:
                    from personality import llm_server
                    log.info("Starting the small chat model (%s)...", self.model_path().name)
                    factory = self._server_factory or llm_server.ServerModel
                    from core import gpu_limit
                    gpu_engine = self._gpu_engine() if (self.gpu_possible() and gpu_limit.chat_level() < 2) else None      # level 2 = the memory guardian put her chat on the processor
                    if gpu_engine is not None:
                        try:
                            self._model = factory(gpu_engine, self.model_path(), threads, gpu=True).start()
                        except Exception:
                            self._gpu_failed = True                       # not again this session: the processor engine does it
                            log.exception("The AI chat engine could not start on the graphics card; using the processor instead")
                            self._model = None
                    if self._model is None:
                        self._model = factory(engine, self.model_path(), threads).start()
                else:
                    from llama_cpp import Llama
                    log.info("Loading the small chat model (%s)...", self.model_path().name)
                    self._model = Llama(model_path=str(self.model_path()), n_ctx=2048, n_threads=threads, verbose=False)
                    log.info("Chat model ready.")
                return True
            except Exception:
                log.exception("The chat model could not be loaded; free chat uses her normal lines")
                self._model = None
                return False

    def unload(self):
        with self._lock:
            model, self._model = self._model, None
        close = getattr(model, "close", None)                 # the engine program is stopped, so its memory comes back
        if close is not None:
            try:
                close()
            except Exception:
                log.debug("Closing the chat model failed", exc_info=True)

    def test(self):
        """For the dashboard's test button (works even when the switch is off). Returns (ok, sentence for the screen)."""
        problem = self.problem()
        if problem:
            return False, problem
        started = time.monotonic()
        messages = build_messages("Say hello to me in one short sentence.", "Friendly")
        holder = {}

        def work():
            try:
                if self._load():
                    holder["text"] = self._model.create_chat_completion(messages=messages, max_tokens=60, temperature=0.8)["choices"][0]["message"]["content"]
            except Exception as exc:
                log.exception("The AI chat test failed")
                holder["error"] = str(exc)
        thread = threading.Thread(target=work, name="llm-test", daemon=True)
        thread.start()
        thread.join(60)
        seconds = time.monotonic() - started
        if thread.is_alive():
            return False, "The AI chat took more than a minute. This PC may be too slow for it."
        text = clean_reply(holder.get("text")) or (holder.get("text") or "").strip()
        if not text:
            return False, "The AI chat started but gave no answer. %s" % holder.get("error", "Check the log.")
        self._last_used = self.clock()
        self._schedule_unload()
        return True, "It works (%.1f seconds). She said: %s" % (seconds, text)

    def _schedule_unload(self):
        if self._timer is not None:
            self._timer.cancel()
        self._timer = threading.Timer(IDLE_UNLOAD_SECONDS + 5, self._unload_if_idle)
        self._timer.daemon = True
        self._timer.start()

    def _unload_if_idle(self):
        if self.settings.get("llm.keep_loaded", False):
            self._schedule_unload()
            return
        if not self._busy and self.clock() - self._last_used >= IDLE_UNLOAD_SECONDS:
            self.unload()
            log.info("Chat model unloaded after being idle.")

    # ---- talking ----
    def reply_stream(self, messages, on_sentence, allow_mature=False, max_sentences=3, max_tokens=120, timeout=None, on_wait=None, wait_after=1.5, fast_start=True):
        """Like reply(), but each sentence is handed to on_sentence(text) THE MOMENT the model has finished it, while the model carries on
        with the next one. So she starts talking after the first sentence, not after the whole answer, and the second is being written while
        she says the first. Returns everything that was passed on (joined), or None if nothing was said (switched off, busy, too slow,
        broken, or an unusable first sentence: the caller then uses her normal lines). A model that cannot stream gives one 'sentence'."""
        if not self.ready() or self._busy:
            return None
        timeout = float(timeout if timeout is not None else self.settings.get("llm.max_seconds", 8) or 8)
        if not str(self.settings.get("llm.model_file", "") or "").strip():
            timeout = max(timeout, float(SIZE_MIN_SECONDS.get(self.model_size(), 0)))
        if self._model is None and self._loader is None:
            timeout += 12
        pieces, cancel = queue.Queue(), threading.Event()

        def work():
            try:
                if not self._load():
                    return
                model = self._model
                streamer = getattr(model, "stream_chat_completion", None)
                options = dict(messages=messages, max_tokens=max_tokens, temperature=0.8, top_p=0.9, repeat_penalty=1.15,
                               stop=["\n\n", "User:", "Commander:"])
                if streamer is None:
                    pieces.put(("whole", model.create_chat_completion(**options)["choices"][0]["message"]["content"]))
                    return
                buffer, first = "", True
                stream = streamer(**options)
                for part in stream:
                    if cancel.is_set():
                        stream.close()
                        return
                    buffer += part
                    if first and fast_start and sentence_end(buffer) is None:
                        clause = first_clause_end(buffer)
                        if clause is not None:
                            pieces.put(("clause", buffer[:clause]))        # a first few words, so her voice can start sooner
                            buffer, first = buffer[clause:], False
                    while True:
                        cut = sentence_end(buffer)
                        if cut is None:
                            break
                        pieces.put(("sentence", buffer[:cut]))
                        buffer, first = buffer[cut:], False
                if re.search(r"[.!?][\"')\]]*\s*$", buffer):
                    pieces.put(("sentence", buffer))                      # the last sentence (a stub cut off by the token limit is dropped)
            except Exception:
                log.exception("The chat model failed on a reply")
            finally:
                pieces.put(("end", None))
                self._busy = False

        self._busy = True
        threading.Thread(target=work, name="llm-stream", daemon=True).start()
        started = time.monotonic()
        spoken, held, waited, clause_said = [], "", False, False
        try:
            while True:
                now = time.monotonic()
                limit = started + timeout + (14.0 if spoken else 0.0)
                if now > limit:
                    log.warning("The chat model took longer than %.0f s; %s", timeout, "stopping there" if spoken else "using her normal chat lines")
                    break
                try:
                    kind, text = pieces.get(timeout=0.2)
                except queue.Empty:
                    if on_wait is not None and not waited and not spoken and 0 < wait_after < timeout and time.monotonic() - started >= wait_after:
                        waited = True
                        try:
                            on_wait()                          # still no first sentence: a short "hmm" while she waits
                        except Exception:
                            log.exception("The thinking line failed")
                    continue
                if kind == "end":
                    break
                if kind == "whole":
                    text = clean_reply(text, allow_mature)
                    if text:
                        on_sentence(text)
                        spoken.append(text)
                    break
                if kind == "clause":
                    text = clean_reply(text.strip().rstrip(",;:") + ",", allow_mature)
                    if not text:
                        break
                    on_sentence(text)                              # does not count as one of the sentences
                    spoken.append(text)
                    clause_said = True
                    continue
                text = (held + " " + text).strip()
                if len(text.split()) < 3:
                    held = text                                     # too short on its own ("Ha."): kept for the next sentence
                    continue
                held = ""
                text = clean_reply(text, allow_mature)
                if not text:
                    break                                           # an unusable sentence: she does not say it, nor anything after it
                on_sentence(text)
                spoken.append(text)
                if len(spoken) - (1 if clause_said else 0) >= max_sentences:
                    break
        finally:
            cancel.set()
            self._last_used = self.clock()
        if spoken:
            self._schedule_unload()
        return " ".join(spoken) or None

    def pick(self, messages, max_tokens=6, timeout=25.0):
        """A SHORT raw answer for choosing from a list ("3 on"), or None. Not cleaned like a chat reply (a bare number would be thrown
        away as too short), and not creative (temperature 0): the same words give the same answer. Used by control/freeform.py (shadow mode)."""
        if not self.ready() or self._busy:
            return None
        if self._model is None and self._loader is None:
            timeout += 12                                      # the first answer also has to start the engine and load the model
        holder = {}

        def work():
            try:
                if not self._load():
                    return
                done = self._model.create_chat_completion(messages=messages, max_tokens=max_tokens, temperature=0.0,
                                                          stop=["\n", "User:", "Pilot:"])
                holder["text"] = done["choices"][0]["message"]["content"]
            except Exception:
                log.exception("The chat model failed on a pick")
            finally:
                self._busy = False

        self._busy = True
        thread = threading.Thread(target=work, name="llm-pick", daemon=True)
        thread.start()
        thread.join(timeout)
        self._last_used = self.clock()
        if thread.is_alive():
            log.warning("The chat model took longer than %.0f s on a pick", timeout)
            return None
        self._schedule_unload()
        text = holder.get("text")
        return str(text).strip() if text else None

    def reply(self, messages, allow_mature=False, max_tokens=48, timeout=None, on_wait=None, wait_after=1.5):
        """One cleaned reply, or None (switched off, busy, too slow, broken, or an unusable answer)."""
        if not self.ready() or self._busy:
            return None
        timeout = float(timeout if timeout is not None else self.settings.get("llm.max_seconds", 8) or 8)
        if not str(self.settings.get("llm.model_file", "") or "").strip():
            timeout = max(timeout, float(SIZE_MIN_SECONDS.get(self.model_size(), 0)))
        if self._model is None and self._loader is None:
            timeout += 12                                      # the first reply also has to start the engine and load the model
        holder = {}

        def work():
            try:
                if not self._load():
                    return
                done = self._model.create_chat_completion(messages=messages, max_tokens=max_tokens, temperature=0.8, top_p=0.9,
                                                          repeat_penalty=1.15, stop=["\n\n", "User:", "Commander:"])
                holder["text"] = done["choices"][0]["message"]["content"]
            except Exception:
                log.exception("The chat model failed on a reply")
            finally:
                self._busy = False

        self._busy = True
        thread = threading.Thread(target=work, name="llm", daemon=True)
        thread.start()
        if on_wait is not None and 0 < wait_after < timeout:
            thread.join(wait_after)
            if thread.is_alive():
                try:
                    on_wait()                          # still thinking: she says a short "give me a second" line
                except Exception:
                    log.exception("The thinking line failed")
            thread.join(max(0.0, timeout - wait_after))
        else:
            thread.join(timeout)
        self._last_used = self.clock()
        if thread.is_alive():
            log.warning("The chat model took longer than %.0f s; using her normal chat lines", timeout)
            return None
        self._schedule_unload()
        return clean_reply(holder.get("text"), allow_mature)
