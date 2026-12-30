"""Every fixed line the bot says to a person, ready-made in English ("en") and Taglish ("tl"), picked by the question's language.
The AI never writes these. The emergency messages are in urgent.py. Greetings and off-topic replies are still written by the AI."""

CONFIRM = {"en": "To be sure, please ask the Barangay Hall.", "tl": "Para sigurado, magtanong po sa Barangay Hall."}
# Ends an answer about a fee or a process.
REMINDER = {"en": "To be sure, please confirm the fee and process with the Barangay Hall.",
            "tl": "Para sigurado, paki-confirm po ang bayad at proseso sa Barangay Hall."}
NOT_IN_DOCUMENTS = {"en": "This isn't in our documents. Please ask the Barangay Hall.", "tl": "Wala po ito sa documents namin. Magtanong po sa Barangay Hall."}
FALLBACK = {"en": "I can't confirm this right now. Please ask the Barangay Hall.", "tl": "Hindi ko po ito ma-confirm ngayon. Magtanong po sa Barangay Hall."}
NOT_DECIDED = {"en": "The document gives this as a reason, not a decision. Please confirm with the Barangay Hall.",
               "tl": "Dahilan lang ito sa document, hindi desisyon. Paki-confirm po sa Barangay Hall."}
HELD = {"en": "The barangay is still checking this. Please ask the Barangay Hall.", "tl": "Tinitingnan pa po ito ng barangay. Magtanong po sa Barangay Hall."}
CHAT_FULL = {"en": "This chat is full. Please start a new one.", "tl": "Puno na po ang chat na ito. Magsimula po ng bago."}
# The offer after a short answer names only what the document really has.
OFFER_LINE = {"en": "Would you like {} too?", "tl": "Gusto n'yo rin po ba ng {}?"}
OFFER = {"en": {"requirements": "the requirements", "steps": "the steps", "fee": "the fee", "time": "the processing time", "who": "who can apply"},
         "tl": {"requirements": "requirements", "steps": "steps", "fee": "bayad", "time": "processing time", "who": "eligibility"}}

# Follow-ups of an offer.
# Somebody asked for a thing the documents say nothing about: say so, and what there is of that kind.
UNLISTED = {"en": "Our documents don't mention {}. For {}, we only have:", "tl": "Walang nabanggit sa documents tungkol sa {}. Sa {}, ito lang po ang meron:"}
UNLISTED_NEAR = {"en": "Our documents don't mention {}. The closest things they cover are:", "tl": "Walang nabanggit sa documents tungkol sa {}. Ito po ang pinakamalapit na meron:"}
UNLISTED_NONE = {"en": "Our documents don't mention {}.", "tl": "Walang nabanggit sa documents tungkol sa {}."}
UNLISTED_END = {"en": "Please ask the Barangay Hall.", "tl": "Magtanong po sa Barangay Hall."}
DECLINED = {"en": "Okay. Just ask if you need anything else.", "tl": "Sige po. Magtanong lang po kung may iba pa kayong kailangan."}
WHAT_ELSE = {"en": "What would you like to know about the barangay's services?", "tl": "Ano po ang gusto n'yong malaman tungkol sa serbisyo ng barangay?"}
WANTED = {"en": "Here is what you need to know.", "tl": "Ito po ang detalye."}
NO_DETAIL = {"en": "The documents do not state {}.", "tl": "Walang nakasaad sa documents tungkol sa {}."}
# When one word names several services ("clearance"), the kinds the documents have are listed.
KINDS = {"en": "Our documents have these:", "tl": "Ito po ang nasa documents namin:"}
WHICH = {"en": "Which one do you need?", "tl": "Alin po ang kailangan n'yo?"}
NOT_LISTED = {"en": "If yours is not listed, please ask the Barangay Hall.", "tl": "Kung wala rito, magtanong po sa Barangay Hall."}

# Earlier wording. It may still be inside saved or written answers, so the reminder takes it out instead of saying the same thing twice.
OLD_CHECK_LINES = ("Para makasigurado, magtanong po sa Barangay Hall.", "To be sure, please check with the Barangay Hall.",
                   "Please confirm the amount at the Barangay Hall before you pay.", "Kumpirmahin po muna ang halaga sa Barangay Hall bago magbayad.",
                   "Please confirm the fee and process with the Barangay Hall first, as the details here may be incomplete or out of date.",
                   "Kumpirmahin po muna sa Barangay Hall ang bayad at proseso, dahil maaaring hindi kumpleto o updated ang detalye rito.")
