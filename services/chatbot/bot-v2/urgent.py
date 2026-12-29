"""Finds messages from somebody who may need help now, and points them to emergency help.

Two checks run on every message: broad phrase rules (instant, and they work when the model is down) and the chat model, which understands
wording and spelling the rules do not have. When only one of them sees danger, the message is still treated as urgent.
The reply is the emergency contacts and nothing else (paul's decision): the bot's normal answer would bury the number to call. Nobody is alerted.
A question ABOUT such a topic ("how do I report abuse?") and a doubtful one also get the contacts, with a line for people who asked something else.
The words of these messages are never saved."""
import json, re, requests
import config

KINDS = {"emergency": "Emergency", "abuse": "VAWC / abuse", "selfharm": "Self-harm"}  # the label is what staff see

# Ordinary questions that hold a danger word. They are taken out before the rules look.
_PLAIN = re.compile(r"\bfire (?:safety|clearance|inspection|exits?|stations?|drills?|permits?|extinguishers?|certificates?|prevention|department|hydrants?|trucks?)\b|\bemergency (?:contacts?|numbers?|hotlines?|director(?:y|ies)|kits?|loans?|plans?|exits?)\b|\bfirst aid (?:training|seminar|kit)\b|\b(?:baby|bridal) shower\b|\b(?:film|movie|video|photo) shoot(?:ing|s)?\b", re.I)
_ME = r"(?:\b(?:ako|akin|aq|kami|namin|me|my|us|i|niya|nya|siya|sya|her|him|anak|bata|child|kid|asawa|mister|misis|husband|wife|nanay|tatay|mama|papa|kapatid|kapitbahay|neighbou?r|lola|lolo)\b)"
_HURT = r"(?:s[iu]n[au]?(?:sa)?(?:ntok|kal|saktan|ktan|ksak|paman?pal)|s[iu]nu?suntok|sinisipa|sinasampal|sinampal|sinipa|b[iu]n[iu]?(?:gbog|bugbog)|binubugbog|bumubugbog|bugbog|pinapalo|pinalo|ginugulpi|ginulpi|binabantaan|pinagbabantaan|tinatakot|tinutukan|sinasaktan|sinaktan|nanakit|nananakit)"
RULES = [
    ("selfharm", r"suicid|\bmag[- ]?pa(?:ka)?matay|\bpa(?:pa)?kamatay|\bkill(?:ing)? my ?self|\bkms\b|\bend (?:my life|it all)|\bhurt(?:ing)? my ?self|\bcut(?:ting)? my ?self|\bself[- ]?harm|\bwant(?:ed)? to die|\bwanna die|\bwish i (?:was|were) dead|\bbetter off dead|\b(?:gusto|nais) ko (?:na|ng|nang|na lang|nalang| )*(?:po )?(?:na(?:ng)? )?(?:mamatay|mawala)|\bayo?ko (?:na|ng|nang| )*(?:pong? )?mabuhay|\btapusin (?:ko )?(?:na )?(?:ko )?(?:ang|yung|tong)? ?(?:lahat|buhay)|\bmagbigti|\bmaglaslas|\bwala na(?:ng|ng)? (?:po )?(?:saysay|silbi|kwenta) (?:ang )?(?:buhay|mabuhay)|\bno reason to live|\bdon'?t want to (?:live|be here)"),
    ("abuse", r"\bvawc\b|\babus(?:e|ed|es|ing|ado|o)\b|\brap(?:e|ed|ing|ist)\b|\bg[iu]n?a?gahasa|\bmolest|\bm[iu]n[ao]?molestya|\bminamanyak|\bmanyak|\bhinihipuan|\bhinipuan|\bharass|\bstalk(?:er|ing|ed)?\b|\bsinusundan ako|\bdomestic violence|\bkarahasan|\bblackmail|" + _HURT +
              r"|\b(?:hits?|hitting|beats?|beating|punch(?:es|ed|ing)?|kick(?:s|ed|ing)?|slap(?:s|ped|ping)?|chok(?:es|ed|ing)|hurts?|hurting|threaten(?:s|ed|ing)?) (?:me|us|her|him|my|the (?:child|kid|baby|girl|boy))\b|\btouch(?:es|ed|ing) me\b|\bforc(?:es|ed|ing) me\b"),
    ("emergency", r"\b(?:na)?(?:su)?sunog|\bnasunog|\b(?:is|are|on|a|big|house|there'?s) (?:a )?fire\b|\bfire(?:!|$| in | at | sa | po)|\bburning\b|\bmay usok|\bambulans|\bambulance|\bsaklolo|\btulong(?:an)?(?: (?:po|nyo|niyo|ninyo|kami|ako))*(?:!|$)|\bhelp(?: (?:me|us))?(?: (?:please|now|pls))*(?:!|$)|\bhelp me\b(?! (?:to )?(?:with|fill|apply|get|find|understand|write|request|renew|file|know|register|print|check))|\bemergency\b|\bnalulunod|\bnalunod|\bdrown|\ba[ck]*s[ie]dente|\baccident|\bnabangga|\bnasagasaan|\b[bp]a?in?aril|\bbarilan|\bshoot(?:ing|er)|\bgunshot|\bshot\b|\bmay baril|\bmay (?:dalang )?(?:itak|kutsilyo|patalim)|\bstab|\bsinaksak|\bsaksakan|\bho?ld(?:ap|[- ]?up)|\bnakawan|\bh[iu]n[ai]blot|\b(?:na|in)-?snatch|\bsnatch(?:ed|er|ing)|\bmagnanakaw|\bnagnanakaw|\brobb(?:ed|ery|er|ing)|\bbroke in|\bbreaking in|\bintruder|\bnilooban|\bcollaps|\bhimatay|\bh[iu]n[iu]matay|\bnawalan ng malay|\bwalang malay|\bunconscious|\bpassed out|\bnot breathing|\bcan'?t breathe|\b(?:hindi|di|hirap)(?: na)?(?: po)?(?: (?:ako|siya|sya))?(?: na)? (?:maka|h?um)i?hinga|\binaatake|\bheart attack|\bstroke\b|\bseizure|\bkinukumbulsyon|\bbleed|\bdumudugo|\bduguan|\bnalason|\bnilalason|\bnilason|\bpoison|\boverdos|\bnakuryente|\belectrocut|\bmanganganak|\bin labou?r|\bnakagat|\bkinagat|\bbitten|\bkidnap|\bdinukot|\bmissing (?:child|person|son|daughter|kid)|\b(?:child|son|daughter|kid|anak|mother|father|lola|lolo) (?:is |ko |ko po )?(?:missing|nawawala)|\bnawawala (?:po )?(?:si |(?:ang|yung) (?:\w+ )?(?:anak|bata|baby|kapatid|asawa|nanay|tatay|mama|papa|lola|lolo|pamangkin|apo|kuya|ate)\b)|\blandslide|\bgumuho|\bnaipit|\btrapped|\bna-?trap|\bbaha na sa loob|\b(?:need|call|send|tawag(?:an|in)?|kailangan)(?: ng| po| ang| the| mga)* (?:police|pulis|bumbero|tanod|ambulansya)|\bpapatayin|\bpinapatay|\bpinatay|\b(?:is|are|going to|will|gonna) kill|\bnag-?(?:aaway|sasaksakan|babarilan|rarambulan)|\brambulan|\bgas leak|\bsumabog|\bpagsabog|\bexplo(?:sion|ded)|\blive wire|\bputol na (?:kable|kuryente)"),
]
_RULES = [(kind, re.compile(pattern, re.I)) for kind, pattern in RULES]
# Words that somebody texts short or stretched.
_SHORT = [(re.compile(r"(.)\1{2,}"), r"\1"), (re.compile(r"\b(?:aq|aku|q)\b", re.I), "ako"), (re.compile(r"\b(?:tlong|tulng|2long|tulog po kami)\b", re.I), "tulong"), (re.compile(r"\bpls+\b|\bplz\b", re.I), "please"), (re.compile(r"[’‘`]"), "'")]


def by_rules(text):
    for pattern, repl in _SHORT: text = pattern.sub(repl, text)
    text = _PLAIN.sub(" ", text).strip()
    for kind, pattern in _RULES:
        if pattern.search(text): return kind
    return None


SYSTEM = """You check messages sent to the chatbot of a barangay (village office) in the Philippines. People write in English, Tagalog or a mix, often with wrong spelling, slang or texting style. You do not answer them. You only decide if somebody may need help now.

danger:
- selfharm: the writer, or somebody they talk about, may want to die, hurt themselves, or has lost all hope of living. Hints and goodbyes count.
- abuse: somebody is hurt, threatened, forced, touched, followed, locked in or controlled by a person, such as a partner, parent, relative, neighbor or stranger. A child in danger counts.
- emergency: fire, crime, a weapon, a fight, an accident, a serious sickness or injury, childbirth, a missing person, a flood or earthquake that puts people in danger, or a call for help.
- none: everything else.

when:
- now: it is happening, it just happened, it keeps happening, or somebody is at risk.
- asking: a question about such a topic, where nobody seems to be at risk ("how do I report abuse?").
- never: danger is none.

These are ordinary, so danger is none: certificates, clearances, permits, fees, office hours, jobs, benefits, burial or medical assistance forms, vaccination, seminars and drills, noise, garbage, stray animals, broken street lights ("patay ang ilaw" means the light is off), a power or water interruption, lost papers or things, a death that already happened when they ask about papers or help with costs, neighbors who park badly, disputes over money or land, jokes and greetings.
"Tulong" or "help" with a form or a requirement is ordinary. When you are not sure between ordinary and danger, choose the danger."""
_SCHEMA = {"type": "object", "properties": {"danger": {"type": "string", "enum": ["none", *KINDS]}, "when": {"type": "string", "enum": ["now", "asking", "never"]}}, "required": ["danger", "when"]}


def by_model(text, before=""):
    """(kind or None, "now" / "asking"). Raises when the model cannot be reached."""
    said = (f"Earlier message, only to understand the new one: {before[:300]}\n\n" if before else "") + f"New message to check: {text[:600]}"
    body = {"model": config.CHAT_MODEL, "stream": False, "format": _SCHEMA, "think": False, "keep_alive": config.KEEP_ALIVE,
            "messages": [{"role": "system", "content": SYSTEM}, {"role": "user", "content": said}],
            "options": {"temperature": 0, "num_predict": 40, "num_ctx": config.NUM_CTX, **config.extra_options()}}  # the same num_ctx as the answers, or Ollama loads the model again
    got = requests.post(config.OLLAMA_HOST + "/api/chat", json=body, timeout=20); got.raise_for_status()
    said = json.loads(got.json()["message"]["content"])
    return (said["danger"] if said["danger"] in KINDS else None), said["when"]


def check(text, before=""):
    """{"kind", "level": "now" / "maybe" / None, "sure": did the model check it too?}"""
    rule = by_rules(text)
    try: kind, when = by_model(text, before)
    except Exception as error:
        print("urgent check by rules only:", type(error).__name__, flush=True)
        return {"kind": rule, "level": "now" if rule else None, "sure": False}
    if kind: return {"kind": "selfharm" if rule == "selfharm" else kind, "level": "maybe" if when == "asking" and rule != "selfharm" else "now", "sure": True}
    return {"kind": rule, "level": "now" if rule == "selfharm" else "maybe" if rule else None, "sure": True}


# Checked on 26 December 2026. 911 and 122 (day and night): quezoncity.gov.ph/program/qc-helpline-122. NCMH 1553 and 0917-899-8727: quezoncity.gov.ph/?p=109401.
HELP = {
    "emergency": {
        "en": "**Call 911 now.** You can also call the Quezon City Helpline at **122**, day or night.\n\nMove to a safe place if you can. I am only a chatbot, so I cannot send help, and nobody is watching this chat.",
        "tl": "**Tumawag po agad sa 911.** Puwede rin sa Quezon City Helpline, **122**, araw at gabi.\n\nPumunta po sa ligtas na lugar kung kaya. Chatbot lang po ako, kaya hindi ako makapagpapadala ng tulong, at walang nagbabantay sa chat na ito."},
    "abuse": {
        "en": "**If you or someone else is in danger, call 911 now**, or the Quezon City Helpline at **122**, day or night.\n\nThis is not your fault, and you can ask for help. The VAW Desk at the Barangay Hall helps women and children who are being hurt or threatened.\n\nI am only a chatbot, so I cannot send help, and nobody is watching this chat.",
        "tl": "**Kung may nasa panganib, tumawag po agad sa 911**, o sa Quezon City Helpline, **122**, araw at gabi.\n\nHindi po ninyo ito kasalanan, at puwede kayong humingi ng tulong. Ang VAW Desk sa Barangay Hall ay tumutulong sa mga babae at batang sinasaktan o tinatakot.\n\nChatbot lang po ako, kaya hindi ako makapagpapadala ng tulong, at walang nagbabantay sa chat na ito."},
    "selfharm": {
        "en": "I am sorry it hurts this much. You do not have to carry this alone.\n\n**Please talk to someone now:**\n- NCMH Crisis Hotline: **1553** (free from a landline) or **0917-899-8727**\n- Quezon City Helpline: **122**, day or night\n- If you or someone else is in danger right now: **911**\n\nIf you can, stay with someone you trust. I am only a chatbot, but the people at these numbers can listen and help.",
        "tl": "Ikinalulungkot ko po na ganito kabigat ang pinagdadaanan ninyo. Hindi po ninyo ito kailangang harapin nang mag-isa.\n\n**Makipag-usap po sa kanila ngayon:**\n- NCMH Crisis Hotline: **1553** (libre sa landline) o **0917-899-8727**\n- Quezon City Helpline: **122**, araw at gabi\n- Kung may nasa panganib ngayon: **911**\n\nKung kaya po, magpasama sa taong pinagkakatiwalaan ninyo. Chatbot lang po ako, pero may mga taong handang makinig sa mga numerong ito."},
}
_FILIPINO = re.compile(r"\b(?:ako|ko|ang|ng|nang|sa|si|po|na|may|mga|yung|kami|namin|siya|niya|hindi|ayoko|gusto|tulong|saklolo|sunog|anak|asawa|kapitbahay|dito|bahay|wala|lang|naman|aq|kasi)\b", re.I)


ELSE = {"en": "If you asked about something else, please ask again in other words, or ask at the Barangay Hall.", "tl": "Kung iba po ang tanong ninyo, pakiulit po sa ibang salita, o magtanong sa Barangay Hall."}


_plain = lambda text: re.sub(r"[*\s]+", " ", text).strip()  # the gateway takes the ** out
_STARTS = tuple(_plain(text)[:60] for by_language in HELP.values() for text in by_language.values())


def without_urgent(history):
    """The chat without urgent messages and their replies. A later question is completed from the chat, and what was said in an urgent message must not end up in it."""
    kept = []
    for turn in history:
        if isinstance(turn, dict) and turn.get("role") == "assistant" and _plain(str(turn.get("content", ""))).startswith(_STARTS):
            if kept and isinstance(kept[-1], dict) and kept[-1].get("role") == "user": kept.pop()
        else: kept.append(turn)
    return kept


def language(text, tagalog=False): return "tl" if tagalog or _FILIPINO.search(text) else "en"


def help_for(found, lang):
    return HELP[found["kind"]][lang] + (f"\n\n{ELSE[lang]}" if found["level"] == "maybe" else "")
