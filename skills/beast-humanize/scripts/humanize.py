#!/usr/bin/env python3
"""Checks a rewritten text. Reads only. Standard library, no network.

check BEFORE AFTER   list every fact that the rewrite lost, changed or invented
tells FILE           list habits that make a text read as machine-written, with line numbers
Use - for one of the files to read it from standard input.
"""
import sys
sys.dont_write_bytecode = True
import argparse, bisect, collections, itertools, os, re, textwrap
sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))  # With PYTHONSAFEPATH=1 Python does not look here by itself
from shared import clean, clip, mask, piped, read_text, secrets, setup, start

SMALL = {w: n for n, w in enumerate("zero one two three four five six seven eight nine ten eleven twelve thirteen fourteen fifteen sixteen seventeen eighteen nineteen".split())}
TENS = {w: n * 10 for n, w in enumerate("twenty thirty forty fifty sixty seventy eighty ninety".split(), 2)}
SCALE = {"hundred": 100, "thousand": 1000, "k": 1000, "million": 10**6, "m": 10**6, "mn": 10**6, "billion": 10**9, "bn": 10**9, "b": 10**9, "lakh": 10**5, "crore": 10**7}
MONTHS = {m: n for n, names in enumerate(("january jan", "february feb", "march mar", "april apr", "may", "june jun", "july jul", "august aug",
                                          "september sep sept", "october oct", "november nov", "december dec"), 1) for m in names.split()}
MONTH = r"(?:(?:january|february|march|april|may|june|july|august|september|october|november|december)\b|(?:jan|feb|mar|apr|jun|jul|aug|sept?|oct|nov|dec)\b(?:\.(?=\s*[\da-z,]))?)"
ORDINALS = "first second third fourth fifth sixth seventh eighth ninth tenth eleventh twelfth".split()
DAYS = "monday tuesday wednesday thursday friday saturday sunday".split()
COMMON = set("""a about above according actually additionally after again against ago all almost along already also although always am an and another any anyone anything are around as at away back
based be because been before being below best better between both but by can cannot check come could currently despite did do does done down due during each either else enough even ever every everyone
everything except few finally first for from full further get give given go going good great had has have having he hello help hence her here hey hi high his how however i if in instead into is it its
just keep know last later least less let like likely long look low made make making many may maybe me meanwhile might more most much must my need needs never new next no nobody none not nothing now of off
often ok okay old on once one only onto or other others otherwise our out over overall own per perhaps please possibly quite rather really recently regarding right same see several shall she should show
since so some someone something sometimes soon still such sure take team than thank thanks that the their them then there therefore these they thing things think this those though through thus to today
together tomorrow tonight too under unfortunately unless until up update upon us use used using usually very via want was way we well were what when whenever where whether which while who whole whose why will with
within without would yes yesterday yet you your start stop run add open close click read write set turn ask tell call send note warning important currently both dear kind regards best cheers sincerely yours
january february march april may june july august september october november december monday tuesday wednesday thursday friday saturday sunday""".split())
MARKERS = {  # Small words that carry the meaning of a sentence. Each kind holds words that can stand for one another
    "a negation": r"\b(?:not|never|no|none|zero|nobody|nothing|neither|nor|cannot|without|hardly|barely|scarcely|free (?:of|from)(?! charge|\s*[\U000f0000-\U000ffffd])|"
                  r"non-?[a-z]{4,}|\w+n['\u2019]t|fail(?:s|ed|ure)?|unable|refus\w+|stop(?:s|ped)?|isnt|dont|cant|wont|avoid\w*|"
                  r"un(?:available|changed|affected|supported|known|safe|clear|confirmed|likely|less)|in(?:complete|correct|valid)|except|lack\w*|missing(?! out)|missed|(?:is|are|was|were|be|been) (?:\w+ )?down(?!\s+[\U000f0000-\U000ffffd])|"
                  r"exclud\w+|rather than|instead of|untouched|forbidden|prohibited|undecided|pending|plus|closed|only)\b",
    "a lower limit": r"\b(?:at least|(?:or|and) (?:more|later|newer|older|higher|above|over|up)|minimum|no (?:fewer|less) than|from|more than|"
                     r"over|above|starting|upwards)\b|\bmin\.",
    "an upper limit": r"\b(?:at most|up to|until|till|no more than|maximum|max|or (?:less|fewer)|below|under|less than|fewer than|within|limit\w*)\b",
    "a deadline": r"\b(?:until|till|by|before|no later than|latest|deadline|ends?|expires?|through|due)\b",
    "a condition": r"\b(?:if|unless|provided|as long as|when(?:ever)?|once|depend\w*|subject to|as soon as|only|in case|should you|where|except|after|without|requires?|need(?:s|ed)?|must)\b",
    "a doubt": r"\b(?:(?-i:may)|might|could|probabl[ey]|possibl[ey]|perhaps|likely|unlikely|roughly|about|around|approximately|approx|nearly|almost|some|estimat\w*|expect\w*|appears?|seems?|seemed|suggests?|think|believe|thought|"
               r"suspect\w*|assum\w+|unclear|not (?:sure|certain|known|confirmed|clear)|unconfirmed|unknown|preliminary|should|potential(?:ly)?|guess|or so|maybe|whether|question|to be confirmed|looks? like|not yet|so far|can)\b",
    "a plan or an attempt": r"\b(?:plan(?:s|ned|ning)? (?:to|for|on)|intend\w*|tr(?:y|ies|ied|ying)|attempt\w*|aim\w*|want(?:s|ed)? to|hop(?:e|es|ed|ing)|going to|will|would|scheduled|propos\w+|target\w*|goal|should|working on|about to|plans?|'ll|\u2019ll|next|to be)\b",
    "that it is only being looked into": r"\b(?:look(?:s|ed|ing)? (?:into|at)|check(?:s|ed|ing)? (?:if|whether|for|on)|consider\w*|explor\w+|investigat\w+|think(?:ing)? about|see (?:if|whether)|ask(?:s|ed|ing)? (?:if|whether|for|about)|examin\w+|review\w*|discuss\w*|question)\b",
    "a duty": r"\b(?:must|shall|requir\w+|ha(?:ve|s|d) to|need(?:s|ed)?|mandatory|obliged|forbidden|prohibited|not allowed|may not|do not|don['\u2019]t|never|always|make sure|be sure|please|only|should|cannot|necessary|important|before|^no|(?<=\. )no)\b",
    "a rank": r"\b(?:the (?:most|least|\w{2,12}est|first|second|third|last|only|best|worst|main|top|biggest|largest)|most|least|tied|main|leading|top|first|last|best|worst|biggest|largest|highest|lowest|chief|primary|more|less|fewer)\b",
    "that it was at the same time": r"\b(?:at the same (?:time|moment|second)|simultaneous\w*|together|in parallel|at once|while|meanwhile|both|coincid\w+|as soon as|the same)\b",
    "a rate": r"\bper (?!cent\b)\w+|\beach\b|\bevery\b|\ba(?:n)? (?:day|week|month|year|hour|night|minute|person|piece)\b|\b(?:daily|weekly|monthly|yearly|annual(?:ly)?|hourly|nightly)\b|/(?:day|week|month|year|h|hour|user|person)\b",
    "who said it": r"\b(?:according to|says?|said|saying|told|tells|claims?|claimed|report(?:s|ed|edly)?|announc\w+|estimat\w+|wrote|writes|confirm\w*|believes?|thinks?|states?|stated|quoted?|by|from|per|calls?|called|describ\w+|mentioned)\b",
    "a reason": r"\b(?:because|so that|due to|owing to|as a result|therefore|since|reason|so|caus\w+|which is why|that is why|that['\u2019]s why|thanks to|after|why|for|to|as|given)\b|:|\u2014|\u2013|\s-\s|[()]",
}
# `Do not press it` is an order, `the results do not show it` and `you do not have to` are none
_MUST = (r"\b(?:must|shall(?! (?:be (?:entitled|allowed|permitted|able|free)|have the right)\b)|required|requires|mandatory|obliged|never|(?<!not )(?<!n['\u2019]t )(?:ha(?:ve|s|d)|need(?:s|ed)?) to)\b|"
         r"(?:^|[,;:.\u2014-]\s?|\b(?:please|then)\s)(?:do not|don['\u2019]t)\b(?! (?:have|need) to\b)")
STRONG = {  # What has to stand in the original before a missing marker is worth a line
    "a negation": MARKERS["a negation"].replace("|undecided|pending|plus|closed|only)", ")").replace("not|never|no|",  # `not below 5` and `no later than 9:00` are limits
        r"(?:not|never)(?!(?: \w+){0,3} (?:exceed\w*|below|above|under|over|(?:less|more|fewer) than)\W+[\U000f0000-\U000ffffd])|no(?! (?:later|sooner|longer|more|less|fewer) than)|"),
    "a lower limit": r"\b(?:at least|or more|or later|and later|minimum|no (?:fewer|less) than|more than)\b",
    "an upper limit": r"\b(?:at most|up to|no more than|maximum|or (?:less|fewer)|less than|fewer than)\b",
    "a deadline": r"\b(?:until|till|no later than|deadline|expires?)\b", "a condition": r"\b(?:if|unless|(?<!by )only|provided that|(?<=, )provided(?! by)|as long as|subject to|except)\b",
    "a doubt": r"\b(?:(?-i:may)|might|could|probabl[ey]|possibly|(?<!not )(?<!soon as )possible|perhaps|likely|unlikely|roughly|about|around|approximately|approx|nearly|almost|estimat\w*|expect\w*|appears?|seems?|seemed|suggests?|suspect\w*|assum\w+|unclear|not (?:sure|certain|known|confirmed|clear)|"
               r"unconfirmed|unknown|preliminary|or so|maybe|to be confirmed|looks? like)\b",
    "a plan or an attempt": r"\b(?:plan(?:s|ned|ning)? to|intend(?:s|ed|ing)? to|(?<!when )(?:tr(?:y|ies|ied|ying)|attempt\w*) to|aims? to|hop(?:e|es|ed|ing) to|going to|want(?:s|ed)? to)\b",
    "that it is only being looked into": r"\b(?:look(?:s|ed|ing)? into|check(?:s|ed|ing)? (?:if|whether)|consider\w*|explor\w+|investigat\w+|think(?:ing)? about|see (?:if|whether))\b",
    "a duty": _MUST + r"|\b(?:forbidden|prohibited|not allowed|may not|always)\b",
    "a rank": r"\b(?:the (?:most|least|only|(?:first|last)(?! (?:coat|layer|step|time|day|week|month|year|minute|hour|page|half|of)\b)|best|worst|biggest|largest|highest|lowest)|tied)\b", "that it was at the same time": r"\b(?:at the same (?:time|moment|second)|simultaneous\w*|in parallel)\b",
    "a rate": r"\bper (?!cent\b)\w+|\b(?:daily|weekly|monthly|yearly|annually|hourly|nightly)\b|(?<=[\d\U000f0000-\U000ffffd] )a(?:n)? (?:day|week|month|year|hour|night|minute|person|piece)\b|(?<=[\U000f0000-\U000ffffd] ) ?each\b|\beach (?:day|week|month|year|hour|night|person|user|child|member|adult|guest|customer|time)\b",
    "who said it": r"\b(?:according to(?! (?:(?:our|my|your|their|the) )?(?:records?|standards?|plans?|schedule|rules?|instructions)\b)|said that|says that|told (?:us|me)|claims? that|claimed|reportedly)\b", "a reason": r"\b(?:because|so that|due to|owing to|as a result of)\b",
}
DUTY = r"\b(?:must|shall|required|requires|mandatory|obliged|ha(?:ve|s|d) to|need(?:s|ed)? to|never|do not|don['\u2019]t)\b"
PASSIVE = r"\b(?:was|were|is|are|been|be|being|got) (?:\w+ly )?\w+(?:ed|en|wn|ne|ught|ept|elt|ost|old|ent|aid|ade|ut)\b"
CAUSE = (r"\b(?:because|due to|owing to|thanks to|caus(?:e|es|ed|ing)|led to|leads to|leading to|trigger(?:s|ed)|result(?:s|ed) (?:in|from)|as a result|therefore|that is why|which is why|so that|"
         r"made (?:it|us|him|her|them|me|people|(?:the )?\w+s) (?!of\b|in\b|by\b|for\b)\w+)\b")
REASON = CAUSE + r"|, (?:as|so)\b|\b(?:since|by|given|in (?:the )?(?:light|view) of|on account of)\b"  # What may have said it before
ORDERS = re.compile(r"[^\w]*(?:please |then |just |now |simply )*(?:add|allow|apply|ask|avoid|book|bring|call|cancel|change|check|choose|clean|click|close|come|confirm|contact|copy|create|delete|do|don['\u2019]t|enter|fill|follow|get|"
                    r"give|go|hand|hold|install|keep|leave|let|look|make|move|never|open|pay|press|put|read|register|remove|replace|reply|report|return|ring|run|save|see|select|send|set|show|sign|start|stay|stop|store|submit|switch|"
                    r"take|tell|try|turn|use|wait|wash|wear|write)\b", re.I)
_NEAR = r")\W{0,3}(?:(?:the|a|an|age|about|around|of|on|end|start|beginning)\W{1,3}){0,3}$"
LIMITS = [  # What the word in front of a number makes of it, and what the words behind it do
    ("a lower limit", re.compile(r"\b(?P<word>at least|minimum|min|(?:more|older|newer|longer|later|larger|bigger|higher|greater|heavier|faster|warmer|hotter) than|"
                                 r"over|above|exceed\w*|after|from|since|starting|beyond|past" + _NEAR, re.I),
     re.compile(r"\W{0,2}(?:(?:or|and) (?:more|later|newer|older|higher|over|above|up)\b|at least\b|minimum\b|\+)", re.I)),
    ("an upper limit", re.compile(r"\b(?P<word>at most|maximum|max|(?:less|fewer|younger|shorter|smaller|lower|earlier|sooner|slower|colder|cooler) than|"
                                  r"under|below|up to|within|by|before|until|till|prior to" + _NEAR, re.I),
     re.compile(r"\W{0,2}(?:(?:or|and) (?:less|fewer|earlier|younger|lower|under|below)|at most|maximum|at the latest)\b", re.I))]
RANGE = [re.compile(r"\bbetween\s+$|^\s*(?:to|-|\u2013)\s*[\U000f0000-\U000ffffd]", re.I),  # Before and behind the first of two numbers, before the second one
         re.compile(r"(?:\bbetween\s+[\U000f0000-\U000ffffd]\s+and|[\U000f0000-\U000ffffd]\s*(?:to|-|\u2013))\s+$", re.I)]
TURNS = re.compile(r"\b(?:no|not|never|cannot)\b\s*$|"  # No more than, must not fall below, never below 2 or above 8
                   r"(?:\b(?:not|never|cannot)\b|n['\u2019]t\b)(?: (?!(?:if|when|while|who|that|for|with|in|on|and|or)\b)\w+){0,4}(?: (?:below|above|under|over)\s+[\U000f0000-\U000ffffd]\s+(?:or|and|nor))?\s*$", re.I)
OPPOSITES = [[re.compile(rf"\b(?:{side})\b", re.I) for side in row.split(" / ")] for row in (  # One side in the original, another in the rewrite
    r"ris(?:e|es|en|ing)|rose|increas\w+|grow\w*|grew|climb\w*|gain\w*|(?:go|goes|going|gone|went) up|up(?: by)?(?=\s+[\U000f0000-\U000ffffd])|raise[sd]? / "
    r"fall(?:s|en|ing)?|fell|drop\w*|decreas\w+|declin\w+|shr[aiu]nk\w*|s[aiu]nk\w*|(?:go|goes|going|gone|went) down|down(?: by)?(?=\s+[\U000f0000-\U000ffffd])|lower(?:s|ed|ing)?|reduc\w+",
    r"enable[sd]?|activ(?:e|ate|ated)|(?:turn|switch)(?:s|ed)? on|on by default / "
    r"disable[sd]?|deactivated?|inactive|(?:turn|switch)(?:s|ed)? off|off by default",
    r"automatic(?:ally)? / manual(?:ly)?|by hand", r"permanent(?:ly)?|open-ended|unlimited|indefinite(?:ly)? / temporar(?:y|ily)|fixed-term|limited",
    r"includ\w+ / exclud\w+", r"accept(?:s|ed)?|approv\w+ / reject\w*|refus\w+|den(?:y|ies|ied)", r"buy(?:s|ing)?|bought|purchas\w+ / sell(?:s|ing)?|sold",
    r"import(?:s|ed|ing)? / export(?:s|ed|ing)?", r"upload\w* / download\w*", r"sen(?:d|ds|t|ding) / receiv\w+", r"win(?:s|ning)?|won / los(?:e|es|t|ing)",
    r"open(?:s|ed)?(?! (?:until|till)\b) / clos(?:e|es|ed)|shut", r"start(?:s|ed)?|begins?|began / stop(?:s|ped)?|end(?:s|ed)?",
    r"public(?:ly)? / private(?:ly)?", r"internal(?:ly)? / external(?:ly)?", r"for free|free of charge / paid|for a fee",
    r"optional / required|mandatory|compulsory", r"left / right", r"north\w* / south\w* / east\w* / west\w*", r"full / empty", r"full-time / part-time",
    r"same / different", r"ahead / behind", r"above / below", r"too (?:few|small|little|short|low|weak) / enough|sufficient|adequate", r"red / green / amber|yellow|orange / blue / black / white", r"spring / summer / autumn|fall(?=\s+[\U000f0000-\U000ffffd]) / winter", r"add(?:s|ed)? / remov(?:e|es|ed)|delet(?:e|es|ed)", r"pass(?:es|ed)? / fail(?:s|ed)?", r"early|earlier|older / late|later|newer",
    r"minimum / maximum", r"higher / lower", r"more / less|fewer", r"horizontal(?:ly)? / vertical(?:ly)?", r"buyers? / sellers?",
    r"tenants? / landlord\w*|landlad\w+", r"halve[sd]? / double[sd]? / triple[sd]? / quadruple[sd]?",
    r"an? hour|per hour|hourly / a day|per day|every day|daily / a week|per week|every week|weekly / a month|per month|every month|monthly / "
    r"a year|per year|every year|yearly|annual(?:ly)? / a night|per night|every night|nightly",
    " / ".join(ORDINALS))]
PLAINER = [row.split() for row in (  # Words that a rewrite may exchange for each other
    "keep kept retain maintain stay remain / leave left depart go went gone exit / come came arrive / use utilize utilise leverage employ apply / "
    "help assist aid facilitate support enable allow let permit / start begin began begun commence launch initiate / "
    "end finish conclude terminate discontinue cease stop complete / buy bought purchase order / show shown demonstrate indicate display reveal / "
    "need require necessitate / get got obtain receive acquire gain fetch / tell told inform notify advise say said mention state explain / "
    "give gave given provide supply offer deliver grant / try attempt endeavour endeavor / choose chose chosen select opt pick / "
    "change modify alter adjust update amend / fix repair resolve correct remedy / find found discover identify detect / "
    "big large huge major significant considerable substantial great / small little minor tiny slight / quick fast rapid swift prompt speedy / "
    "many numerous several multiple various / enough sufficient adequate / job role position post / firm company business / "
    "customer client guest user visitor / bill invoice / phone telephone call ring contact / site website page / app application program / "
    "error issue problem bug fault defect / picture image photo / kid child children / car vehicle / heat preheat warm / "
    "mix stir whisk beat blend combine / cut chop slice / answer reply respond response / "
    "ask request inquire enquire / send sent submit transmit forward / check verify review examine inspect / make made create build built produce generate / "
    "work function operate operational run ran / live reside / go went proceed move / meet met gather / happen occur arise / see saw seen view / look search seek / "
    "easy simple straightforward / hard difficult tough challenging / important crucial vital key essential / new recent latest / "
    "old previous former legacy existing / whole entire complete full / part component section / cause trigger lead led result / "
    "pay paid payment / message note mail email letter / ignore disregard / everyone everybody all / broken broke break damage / staff employee worker personnel / refund reimburse repay / "
    "talk speak spoke spoken discuss").split(" / ")]
HOW_MANY = [("all", r"\b(?:all|every|everyone|everything|always|entire(?:ly)?|whole|completely|fully|both)\b"), ("most", r"\b(?:(?<!at )(?<!the )most|mostly|majority|usually|largely)\b"),
            ("some", r"\b(?:some|several|a few|few|many|partly|partially|sometimes|part of|a number of|certain)\b"), ("none", r"\b(?:no|none|never|nobody|nothing|not any)\b")]
PRAISE = """seamless seamlessly robust powerful comprehensive cutting-edge intuitive lightweight effortless effortlessly innovative exceptional elevate unlock empower leverage delve tapestry testament underscore underscores pivotal
foster garner boasts vibrant intricate meticulous meticulously showcase showcases streamline streamlined game-changer ever-evolving fast-paced landscape realm nuanced holistic dependable groundbreaking transformative
crucial vital world-class best-in-class state-of-the-art next-level revolutionary sleek timeless""".split()
IDIOMS = re.compile(r"\b(?:in no time|no doubt|not only|not just|no wonder|no matter|why not|no problem|no longer than|at all|after all|above all|first of all|once and for all|all about|for example|if you (?:like|want|have (?:any )?questions)|"
                    r"(?:do not|don['\u2019]t) hesitate|at no (?:extra |additional |further )?(?:cost|charge)|(?:appreciate|grateful|great|nice|kind)(?: it)? if you (?:could|would)|"
                    r"whether you['\u2019]re|nothing short of|second to none|last but not least|most of all|as if|(?<=, )if not)\b", re.I)
FEELING = re.compile(r"\b(?:sorry|apologi[sz]\w*|regret\w*|thrilled|excit(?:ed|ing)|delighted|proud|love|loved|grateful|honou?red|unfortunately|sadly|pleased|glad|passionate|happy|worried|frustrat\w+)\b", re.I)
FIRST = re.compile(r"\b(?:I|me|my|mine|myself)\b|\bI['\u2019](?:m|ve|ll|d)\b")
WE = re.compile(r"\b(?:we|us|our|ours)\b", re.I)
PROMISE = re.compile(r"\b(?:(?:I|we)(?:['\u2019]ll| will| shall| can(?!['\u2019]t|not\b| not\b)| am going to| are going to)|let you know|keep you (?:posted|updated|informed)|get back to you|follow up|guarantee\w*|promise\w*|commit(?:ted)? to|happy to|feel free|"
                     r"don['\u2019]t hesitate|reach out|look(?:ing)? forward)\b", re.I)
WARNING = re.compile(r"\b(?:warning|caution|danger\w*|important|do not|don['\u2019]t|never|must not|beware|irreversibl\w+|cannot be undone|permanent(?:ly)?|risk\w*|unsafe|back ?up)\b", re.I)
WORD = re.compile(r"[^\W\d_]+(?:['\u2019-][^\W\d_]+)*")
FILLER = set("""a about also although am an and any are as at be been being both but by can could did do does doing done each else even for from had has have having he her here hers him his how i if in into is
it its just may me might more most much must my nor not of off on once only onto or our ours out over own per please quite rather really she should so some such than that the their theirs them then there these
they this those though to too up upon us very via was we were what when where which while who whom whose why will with within would yes you your yours shall let get got go going now ok okay cannot no never
without until unless because since after before during through whether still yet already currently d ll re ve s t m""".split())
PADDING = re.compile(  # Phrases that a good rewrite may drop
    r"\b(?:I (?:just )?(?:wanted|am writing|'m writing|would like|'d like) to (?:reach out|let you know|inform you|touch base|check in|follow up|say|mention|note|share)(?: (?:and|to) (?:let you know|inform you|say|share))?(?: that| about)?|"
    r"(?:I |we )?(?:just )?want(?:ed)? to give (?:you|you all|everyone) a (?:quick )?heads[- ]up(?: that| about)?|(?:to )?let you know that|please (?:be advised|note|be aware) that|(?:it is|it['\u2019]s) (?:important|worth|essential|crucial|vital) (?:to (?:note|mention|remember)|noting|mentioning) that|(?:it )?should be noted that|"
    r"I hope (?:this|you)[^.!?\n]{0,60}|as (?:you may (?:know|be aware)|per (?:our|my|your) [^,.\n]{0,40})|at (?:this|the present) (?:point in )?(?:time|moment)|in order|due to the fact that|"
    r"(?:thank you|thanks)(?: (?:so much|very much|again|in advance))?(?: for your [^.!?\n]{0,60})?|(?:best|kind|warm) regards|in conclusion|to summari[sz]e|overall|furthermore|moreover|additionally)\b", re.I)


# ---------- finding the facts ----------

EXACT = [  # Parts that a rewrite may move but never change
    ("code block", re.compile(r"^[ \t]{0,12}(?P<f>`{3,}(?!`)|~{3,}(?!~))[^\n]*\n(?P<inside>[\s\S]{0,200000}?)^[ \t]{0,12}(?P=f)[ \t]*$|"
                              r"<pre\b[^<>]*>(?P<html>[^<]*(?:<(?!/?pre\b)[^<]*)*)</pre>", re.M | re.I)),
    ("code block", re.compile(r"(?m)^(?![ \t>]|[-*+] |\d+[.)] )[^\n]+\n[ \t]*\n(?P<inside>(?:(?: {4}|\t)[^\n]*(?:\n|\Z)|[ \t]*\n(?= {4}|\t))+)")),
    ("code", re.compile(r"(?<!`)(`{1,2})(?!`)[^\n]{1,400}?(?<!`)\1(?!`)|<code>[^<\n]{1,400}</code>")),
    ("link", re.compile(r"\b(?:https?|ftp|mailto|sftp|s3|abfss?)://?(?:\[hidden: [^\]\n]{1,60}\]|[^\s<>\"'`\])}]){3,2000}")),
    ("secret", re.compile(r"\[hidden: [^\]\n]{1,60}\]")),  # See hide
    ("e-mail address", re.compile(r"(?<![\w.+-])[\w.+-]{1,64}@[\w-]{1,63}(?:\.[\w-]{1,63}){1,5}")),
    ("placeholder", re.compile(r"\{\{[^{}\n]{1,80}\}\}|\$\{[^{}\n]{1,80}\}|(?<!\{)\{[A-Za-z_][\w.]{0,60}\}|%[sd]\b|<[A-Za-z_][\w -]{0,40}>|\[(?:name|date|company|your [\w ]{1,30}|insert [\w ]{1,30}|tbd|x+)\]", re.I)),
    ("file or path", re.compile(r"(?<![\w/@:.])(?:~|\.{1,2})?(?:/[\w.@+-]{1,80}){2,12}/?|\b[A-Za-z]:\\[\w.\\ -]{2,120}\w|(?<![\w/.@-])[\w-]{1,60}\.(?:py|js|ts|tsx|jsx|json|ya?ml|md|txt|csv|xlsx?|docx?|pptx?|pdf|sql|cs|"
                                r"java|go|rs|rb|php|sh|ps1|bicep|tf|xml|html?|css|log|zip|toml|ini|env|exe|dll|png|jpe?g|svg)\b")),
    ("reference", re.compile(r"(?<![\w#-])#\d{1,9}\b|\b[A-Z][A-Z0-9]{1,9}-\d{1,9}\b|(?<![\w@])@[A-Za-z][\w.-]{1,40}|"
                             r"\b(?=[0-9a-f]{0,39}\d)(?=[0-9a-f]{0,39}[a-f])[0-9a-f]{7,40}\b|\bv\d+(?:\.\d+){0,3}(?:-[\w.]{1,20})?\b|"
                             r"(?<![\w.])(?!\d{1,2}\.\d{1,2}\.(?:19|20)\d\d\b)\d+\.\d+\.\d+(?:[.-]\w[\w.]{0,18}\w|[.-]\w)?(?!\w|\.\d)")),
]
QUOTE = re.compile(r"[\"\u201c]([^\"\u201c\u201d\n]{3,600})[\"\u201d]")
DATES = [
    (re.compile(r"\b(\d{4})-(\d{2})-(\d{2})\b"), lambda m: (m[1], m[2], m[3])),
    (re.compile(r"\b(\d{1,2})(?:st|nd|rd|th)?(?: of)? (" + MONTH + r")(?:,? (\d{4})\b)?", re.I), lambda m: (m[3], MONTHS[m[2].lower().rstrip(".")], m[1])),
    (re.compile(r"\b(" + MONTH + r") (\d{1,2})(?:st|nd|rd|th)?\b(?!:)(?:,? (\d{4})\b)?", re.I), lambda m: (m[3], MONTHS[m[1].lower().rstrip(".")], m[2])),
    (re.compile(r"\b(" + MONTH + r") (\d{4})\b", re.I), lambda m: (m[2], MONTHS[m[1].lower().rstrip(".")], None)),
    (re.compile(r"(?<![\w./])(\d{1,2})([./])(\d{1,2})\2((?:19|20)\d\d)\b"), lambda m: (m[4], m[1], m[3]) if int(m[3]) > 12 else (m[4], m[3], m[1])),  # 14/05/2026
]
TIMES = re.compile(r"(?<![\d:.])(\d{1,2})(?:[:.](\d{2}))?(?::\d{2})? ?([ap])(?:m\b|\.m\b\.?)|(?<![\d:.])([01]?\d|2[0-3]):([0-5]\d)(?::[0-5]\d)?(?!\d|:\d)|\b(noon|midnight)\b", re.I)
TO_TWELVE = "|".join(list(SMALL)[1:13])
SPOKEN = re.compile(rf"\b(half|(?:a )?quarter) (past|to) ({TO_TWELVE}|\d{{1,2}})\b(?! ?[ap]m)|"
                    rf"\b({TO_TWELVE}|\d{{1,2}}) o['\u2019]?clock\b(?: in the (morning|afternoon|evening))?", re.I)
UNITS = {}  # Every spelling: one name
for names_ in ("mm millimet", "cm centimet", "km kilomet", "m met", "kg kilo kilos kilogram", "g gram", "mg milligram", "mcg microgram", "time x",
               "gb gib gigabyte", "mb mib megabyte", "kb kib kilobyte", "tb tib terabyte", "ms millisecond", "sec secs second", "min mins minute",
               "h hr hrs hour", "day", "week wk wks", "month", "year yr yrs", "night", "kwh", "kw kilowatt", "mw megawatt", "w watt", "v volt",
               "ml millilit", "l lit", "px pixel", "mph", "km/h kph", "eur euro \u20ac", "usd dollar $", "gbp pound \u00a3", "inr rupee \u20b9",
               "chf franc", "jpy yen \u00a5", "sek", "nok", "dkk", "pln", "word", "page", "user", "seat", "mile", "inch", "feet ft foot",
               "point pt pts", "token"):
    for name_ in names_.split():
        UNITS[name_] = names_.split()[0]
SIZES = [{"sec": 1, "min": 60, "h": 3600, "day": 86400, "week": 604800}, {"month": 1, "year": 12},  # 90 minutes: 1.5 hours
         {"mg": 1, "g": 1000, "kg": 10**6}, {"mm": 1, "cm": 10, "m": 1000, "km": 10**6}]
DEGREES = re.compile(r"[ \u00a0]?(?:\u00b0|degrees?\b)[ \u00a0]?(C|Celsius|F|Fahrenheit)?(?!\w)", re.I)
UNIT_WORD = re.compile(r"[ \u00a0-]?(?:(?:Swiss|US|British|Indian|Japanese|more|further|extra|additional|full|whole) )?"
                       r"(km/h|(?:millimet|centimet|kilomet|met|lit|millilit)(?:er|re)s?|[A-Za-z]{1,12}|\u20ac|\u00a3|\u20b9)(?![\w])")


def unit_of(rest):
    """The unit that follows a number, and how much of the text it takes."""
    m = DEGREES.match(rest)
    if m:
        return "\u00b0" + (m.group(1) or "")[:1].upper(), m.end()
    m = UNIT_WORD.match(rest)
    if not m:
        return "", 0
    word = m.group(1).lower()
    word = re.sub(r"(?:er|re)s?$", "", word) if re.match(r"(?:milli|centi|kilo)?(?:met|lit)(?:er|re)", word) else word
    for form in (word, word[:-1] if word.endswith("s") else word, word[:-2] if word.endswith("es") else word):
        if form in UNITS and (len(form) > 1 or m.group(0)[:1] != " " or m.group(1) in ("W", "V", "h", "l", "L", "g")):
            return UNITS[form], m.end()
    return "", 0


UNIT = r"(?:%|percent\b|per ?cent\b|pct\b|(?:hundred|thousand|million|billion|lakh|crore|mn|bn|k|m|b)\b)"
NUMBER = re.compile(r"(?<![\w.,])([-\u2212+]?)([$\u20ac\u00a3\u00a5\u20b9]|\b(?:EUR|USD|GBP|INR|CHF)(?= ?\d))? ?(\d{1,3}(?:\.\d{3})+,\d+|\d{1,3}(?:[, \u00a0\u202f']\d{3})+(?:\.\d+)?|\d{1,3}(?:\.\d{3}){2,}|\d+(?:[.,]\d+)?)(?: ?(" + UNIT + r"))?(?![\w]*\d)", re.I)
DOZEN = re.compile(r"\b(half a|a|one|two|three|\d+) dozen\b", re.I)
_UNDER_100 = rf"(?:(?:{'|'.join(TENS)})(?:[- ](?:{'|'.join(list(SMALL)[1:10])}))?|{'|'.join(list(SMALL)[1:])})"
_UNDER_1000 = rf"(?:(?:{_UNDER_100}|an?) hundred(?: (?:and )?{_UNDER_100})?|{_UNDER_100})(?: and a half)?"
SPELLED = re.compile(rf"\b(?:(?:{_UNDER_1000}|an?) (?:thousand|million|billion|lakh|crore)(?: (?:and )?{_UNDER_1000})?|{_UNDER_1000})(?: (percent|per cent))?\b", re.I)
_SPAN = r"(hour|day|week|month|year|minute|mile)"
PART = re.compile(rf"\b(half|(?:a )?quarter of|three[- ]quarters of) an? {_SPAN}\b|\ban? {_SPAN} and a (half|quarter)\b|"
                  r"\b(an?|one|two|three|four|five|[1-9])( |/)(half|halves|thirds?|quarters?|fifths?|tenths?|[2-9])(?= of\b)|"
                  r"\bhalf (?=of\b|the\b|an?\b)|\b(twice)\b|\bQ([1-4])\b|\b(first|second|third|fourth) quarter\b", re.I)
YEAR = re.compile(r"(?:19|20)\d\d")
CLOCK = re.compile(r"\b(?:at|from|until|till|to|by|before|after|between|and|around)\s*$|[-\u2013]\s*$", re.I)  # What stands before an hour without minutes


def value(text, scale=""):
    text = re.sub(r"[ \u00a0\u202f']", "", text)
    if re.fullmatch(r"\d{1,3}(\.\d{3})+,\d+", text):
        text = text.replace(".", "").replace(",", ".")
    elif re.fullmatch(r"\d{1,3}(\.\d{3}){2,}", text):
        text = text.replace(".", "")
    elif re.fullmatch(r"\d{1,3}(,\d{3})+(\.\d+)?", text):
        text = text.replace(",", "")
    else:
        text = text.replace(",", ".")
    n = float(text) * SCALE.get((scale or "").lower(), 1)
    return ("%.6f" % n).rstrip("0").rstrip(".")


def spelled(words):
    """The number in words such as `two hundred and fifty thousand` or `one and a half`."""
    total = part = 0
    for w in re.findall(r"[a-z]+", words.lower()):
        if w == "hundred":
            part = (part or 1) * 100
        elif w in SCALE:
            total, part = total + (part or 1) * SCALE[w], 0
        else:
            part += .5 if w == "half" else SMALL.get(w, TENS.get(w, 0))
    return total + part


TOKENS, KEY_OF = {}, {}  # (kind, key): one private character that stands for this fact in both texts. And the way back to the key
DAY = re.compile(r"(?:date|time|year|quarter) |[A-Z][a-z]+day$")


OCCURRENCE = re.compile("[\U00100000-\U0010ffff]")  # Behind a sign while a text is read: which of its places this is
SIGN = re.compile("[\U000f0000-\U000ffffd]([\U00100000-\U0010ffff])")


def is_token(char):
    return "\U000f0000" <= char <= "\U000ffffd"


class Facts:
    """Everything in a text that a rewrite must keep, each with the words it was written in."""

    def __init__(self, text):
        self.text = text
        self.exact = collections.defaultdict(collections.Counter)
        self.said, self.shown, self.units, self.written = {}, {}, collections.defaultdict(dict), []  # units: how each was written. written: the words of every sign in this text
        self.other = collections.defaultdict(list)  # What a number can mean as well: [(number, unit)]
        rest = text
        for kind, pattern in EXACT:
            rest = pattern.sub(lambda m, kind=kind: self.take(m, kind), rest)
        rest = re.sub(r"^([ \t]*)\d{1,3}[.)](?=[ \t])", r"\1-", rest, flags=re.M)  # The numbers of steps are layout
        self.quotes = [SIGN.sub(lambda m: self.written[ord(m[1]) - 0x100000], q) for q in QUOTE.findall(rest) if len(q.split()) > 2]
        self.numbers = collections.Counter()
        for pattern, build in DATES:
            rest = pattern.sub(lambda m, b=build: self.date(m, b), rest)
        rest = TIMES.sub(self.time, SPOKEN.sub(self.spoken, rest))
        rest = DOZEN.sub(lambda m: self.count(str(6 if m.group(1).lower() == "half a" else 12 * int(SMALL.get(m.group(1).lower(), m.group(1) if m.group(1).isdigit() else 1))), m.group(0)), rest)
        rest = PART.sub(self.part, rest)
        rest = re.sub(r"(?<![\w.,-])0(?= [a-z]{3,})", lambda m: m[0] if unit_of(m.string[m.end():m.end() + 24])[0] else "zero", rest)  # 0 errors: no errors
        rest = re.sub(r"\b(\d{1,2})(?:st|nd|rd|th)\b", lambda m: ORDINALS[int(m[1]) - 1] if 0 < int(m[1]) < 13 else self.count(m[1] + "th", m[0], or_else=m[1]), rest)
        rest = self.figures(re.sub(r"(?<![\w.,])(\d[\d.,]{0,20}) ?[x\u00d7] ?(?=\d)", r"\1 x ", rest))  # 40x30 cm
        rest = re.sub(r"(?<![\w.,-])\d\w*", lambda m: self.count(m[0].lower(), m[0]), rest)  # What is left, such as 3D or 1080p
        for day in DAYS:
            rest = re.sub(r"\b" + day + r"s?\b|\b" + day[:3] + r"\b\.?(?=[ ,]\s?[\d\U000f0000-\U000ffffd])", lambda m, d=day: self.count(d.capitalize(), m.group(0)), rest, flags=re.I)
        self.plain, self.places, at = OCCURRENCE.sub("", rest), collections.defaultdict(list), 0  # places: where in the text each sign stands, and for which words
        for m in OCCURRENCE.finditer(rest):
            self.places[rest[m.start() - 1]].append((m.start() - 1 - at, self.written[(ord(m[0]) - 0x100000)]))
            at += 1

    def take(self, m, kind):
        """An exact part gives way to its sign. Code counts by what stands in it, whether it is fenced, indented or in HTML."""
        raw, before = m.group(0), ""
        if kind == "code block":
            inside = m.group("inside") if m.group("inside") is not None else m.group("html")
            before = raw[:m.start("inside") - m.start()] if raw[:1] not in " \t`~<" else ""  # Indented code comes with the line above it
            if before and re.search(r"(?m)^(?!\s*(?:#|//|--)).*[^\W\d_]{2}[.!?]$", inside):
                return raw  # A paragraph that is only indented
            key = textwrap.dedent(re.sub(r"[ \t]+$", "", inside, flags=re.M)).strip("\n")
            self.exact[kind][key] += 1
            return before + self.token(kind, key, key) + "\n" * bool(before)
        raw = raw.rstrip(".,;:!?*_") if kind == "link" else raw
        self.exact[kind][raw] += 1
        return self.token(kind, raw, raw) + (m.group(0)[len(raw):] if kind == "link" else "")

    def token(self, kind, key, words):
        char = TOKENS.setdefault((kind, key), chr(0xF0000 + len(TOKENS)))
        KEY_OF[char] = key if kind == "number" else ""
        words = " ".join("".join(self.shown.get(c, c) for c in OCCURRENCE.sub("", words)).split())
        self.shown.setdefault(char, words)
        if len(self.written) >= 0xFFFE:
            return f" {char} "
        self.written.append(words)
        return f" {char}{chr(0x100000 + len(self.written) - 1)} "

    def show(self, sentence):
        """The words of the text again. The same number can be `2 GB` here and `twice` there, so it depends on the place."""
        start, out = max(self.plain.find(sentence), 0), []
        for i, c in enumerate(sentence):
            places = self.places.get(c) if is_token(c) else None
            k = bisect.bisect_left(places, (start + i, "")) if places else 0
            out.append(places[k][1] if places and k < len(places) and places[k][0] == start + i else self.shown.get(c, c))
        return clip(re.sub(r" ([.,;:!?)])|(\() ", r"\1\2", " ".join("".join(out).split())), 150)

    def figures(self, text):
        """Every number, in digits or words, gives way to its sign, with its unit. In `2 to 3 days` both are days."""
        rows, out, at = [], [], 0
        for m in sorted([*NUMBER.finditer(text), *SPELLED.finditer(text)], key=lambda m: m.start()):
            if not rows or m.start() >= rows[-1][1]:
                rows += [self.figure(m, text) if m.re is NUMBER else self.in_words(m, text)]
                rows = rows if rows[-1] else rows[:-1]
        listed = False
        for a, b in zip(rows[-2::-1], rows[:0:-1]):
            between = text[a[1]:b[0]].strip(" \u00a0").lower()
            listed = between.lstrip(", ") in ("and", "or") or between == "," and listed  # 3, 5 and 10 mg
            if (listed or between in ("-", "\u2013", "\u2014", "to", "/")) and not a[3] and a[2][-1] not in "%s" and not YEAR.fullmatch(a[2]):
                a[2], a[3] = a[2] + "%" * (b[2][-1] == "%"), b[3]
        for a, b in zip(rows, rows[1:]):  # EUR 40-50
            if a[3] in ("eur", "usd", "gbp", "inr", "chf", "jpy") and not b[3] and b[2][-1] != "%" and re.fullmatch(r"\s?(?:-|\u2013|to)\s?", text[a[1]:b[0]]):
                b[3] = a[3]
        for start, end, key, unit in rows:
            words = text[start:end].strip()
            if not unit and re.fullmatch(r"1?\d|2[0-4]", key) and CLOCK.search(text[max(start - 12, 0):start]):
                self.other[key] += [(f"time {int(key) % 24:02d}:00", ""), (f"time {(int(key) + 12) % 24:02d}:00", "")]
            if re.match(r"\d{1,3}\.\d{3}(?!\d)", words):  # 1.500 is 1500 in half of Europe
                self.other[key].append((re.match(r"[\d.]+", words)[0].replace(".", ""), unit))
            out += [text[at:start], self.count(key, words, unit)]
            at = end
        return "".join(out) + text[at:]

    def figure(self, m, text):
        """[start, end, number, unit] of a number in digits."""
        sign, money, digits, raw = m.groups()
        unit, ahead, end = (raw or "").lower(), text[max(m.start() - 12, 0):m.start()], m.end()
        minus = sign in ("-", "\u2212") and ahead[-1:] in ("", " ", "(", "\n", "\t") and not re.search(r"\d\s*$", ahead)
        percent, name = "%" if unit in ("%", "percent", "pct", "per cent") else "", UNITS.get((money or "").lower(), "")
        if raw == "m" and not money:  # 5 m is a length, 5M are five million
            unit, name = "", "m"
        elif not percent and not name:
            name, size = unit_of(text[end:end + 24])
            end += size
        if re.match(r"(?!s\b)[^\W\d_]", text[end:end + 2]):
            return None  # The 3 of 3D is no number
        exact = re.fullmatch(r"\d+\.\d*0", digits) and not (money or name or percent or unit)  # Version 2.10 is not 2.1
        points = re.match(r"\s?(?:percentage points?|pp\b)", text[m.end():m.end() + 24])
        key = ("-" if minus else "") + (digits if exact else value(digits, unit)) + percent + (" points" if points else "")
        return [m.start() + (len(sign) if not minus else 0), end, key, name]

    def in_words(self, m, text):
        """The same for a number in words. `one` is a number only before a measure of time, as in `one day`."""
        name, size = ("", 0) if m.group(1) else unit_of(text[m.end():m.end() + 24])
        if m.group(0).lower() != "one" or name in ("min", "h", "day", "week", "month", "year", "night"):
            return [m.start(), m.end() + size, value(str(spelled(m.group(0)))) + "%" * bool(m.group(1)), name]

    def part(self, m):
        """`half an hour`, `two thirds of`, `twice`, `Q3`: numbers that do not look like one."""
        share, words = {"half": .5, "quarter": .25, "quarter of": .25, "a quarter of": .25}, m.group(0)
        if m[8]:
            return self.count("2", words, "time")
        if m[9] or m[10]:
            return self.count("quarter " + (m[9] or str(ORDINALS.index(m[10].lower()) + 1)), words)
        if m[2] or m[3]:
            n = share.get(m[1].lower(), .75) if m[2] else 1 + share[m[4].lower()]
            return self.count(value(str(n)), words, UNITS[(m[2] or m[3]).lower()])
        low = {"hal": 2, "thi": 3, "qua": 4, "fif": 5, "ten": 10}.get((m[7] or "half")[:3].lower()) or int(m[7])
        top = SMALL.get((m[5] or "a").lower(), int(m[5]) if (m[5] or "").isdigit() else 1)
        return self.count(f"{top * 100 // low}%" if top * 100 % low == 0 else f"{top}/{low}", words)

    def count(self, key, words, unit="", or_else=None):
        """A number, date or time gives way to its sign."""
        self.numbers[key] += 1
        self.said.setdefault(key, " ".join(OCCURRENCE.sub("", words).split()))
        self.other[key] += [(or_else, "")] if or_else else []  # The 25th birthday of who turns 25
        if unit:
            self.units[key].setdefault(unit, " ".join(words.split()))
        for sizes in (x for x in SIZES if unit in x):
            for name, size in sizes.items():
                n = float(key) * sizes[unit] / size
                if name != unit and abs(n * 100 - round(n * 100)) < 1e-6:
                    self.other[key].append((value(f"{n:.2f}"), name))
        return self.token("number", key, words)

    def date(self, m, build):
        try:
            y, mo, d = build(m)
            if d and int(d) > 31 or int(mo) > 12:
                return m.group(0)
        except (TypeError, ValueError, KeyError):
            return m.group(0)
        name = lambda mo, d: "date " + "-".join(filter(None, (f"{int(mo):02d}", f"{int(d):02d}" if d else None)))
        out = self.count(name(mo, d), m.group(0))
        if "/" in m.group(0) and int(d) < 13:  # 05/04 is in May for some and in April for others
            self.other[name(mo, d)].append((name(d, mo), ""))
        if y:
            self.count("year " + str(int(y)), m.group(0))
        return out

    def time(self, m):
        if m.group(6):
            h, mi = (12 if m.group(6).lower() == "noon" else 0), 0
        elif m.group(3):
            h, mi = int(m.group(1)) % 12 + (12 if m.group(3).lower() == "p" else 0), int(m.group(2) or 0)
        else:
            h, mi = int(m.group(4)), int(m.group(5))
            self.other[f"time {h:02d}:{mi:02d}"] += [(f"time {h + 12:02d}:{mi:02d}", "pm")] if h < 12 else []  # 6:15 where the other text has 6:15 pm
        return self.count(f"time {h:02d}:{mi:02d}", m.group(0))

    def spoken(self, m):
        """`half past three` can be 3:30 and 15:30, `3 o'clock in the afternoon` only one of them."""
        hour = (m[3] or m[4]).lower()
        minutes = (SMALL.get(hour) or int(hour)) * 60 + (0 if m[4] else (30 if m[1].lower() == "half" else 15) * (1 if m[2].lower() == "past" else -1))
        clock = lambda n: "time %02d:%02d" % divmod(n % 1440, 60)
        key = clock(minutes % 720 + 720 * ((m[5] or "").lower() in ("afternoon", "evening")))
        self.other[key] += [] if m[5] else [(clock(minutes % 720 + 720), "")]
        return self.count(key, m.group(0))


def align(one, two):
    """A fact that the texts give in different forms, such as 30 minutes and half an hour, gets the same sign in both."""
    for a, b in ((one, two), (two, one)):
        for key in [k for k in a.numbers if k not in b.numbers]:
            same = next((k for k, unit in a.other.get(key, ()) if k in b.numbers and k not in a.numbers and
                         (not unit or unit in b.units.get(k, ()) or unit == "pm" and a is two and re.search(r"p\.?m", b.said[k], re.I))), None)
            old = TOKENS["number", key]
            if same:
                new = TOKENS["number", same]
                a.plain, a.shown[new], a.places[new] = a.plain.replace(old, new), a.shown[old], a.places.pop(old, [])
                a.numbers[same], a.said[same], a.units[same] = a.numbers.pop(key), a.said[key], dict(b.units.get(same, ()))
            elif key.isdigit() and 0 < int(key) < 13 and re.search(rf"\b{ORDINALS[int(key) - 1]}\b", b.plain, re.I):  # After 12 minutes: in the 12th minute
                del a.numbers[key]
            elif key == "1":  # `One cable`, `a day` or `an hour` in the other text
                units = "|".join(word for word, name in UNITS.items() if name in a.units.get(key, ()) and word.isalpha())
                if re.search(r"\b(?:one|single)\b" + rf"|\b(?:an?|per|every|each) (?:{units})\b" * bool(units), b.text, re.I):
                    a.plain = a.plain.replace(old, a.said[key])
                    del a.numbers[key]


def line_at(text, at):
    return text[text.rfind("\n", 0, at) + 1:at + 200].split("\n")[0]


def names(text):
    """Capitalised words and abbreviations. The value is True for a doubtful one: an unusual word that only stands at the start of a sentence."""
    found = collections.OrderedDict()
    for m in re.finditer(r"(?<![\w'\u2019])[^\W\d_][\w]*(?:[-'\u2019&][^\W_][\w]*)*", text):
        w = m.group(0)
        if not (w[0].isupper() or re.search(r"[a-z][A-Z]", w)) or w in ("I", "A", "O"):
            continue
        base = re.sub(r"['\u2019](?:s|re|ll|ve|d|m|t)$", "", w)
        if base.lower() in COMMON and (base != w or base.lower() not in MONTHS) or base in ("I", "We", "You", "They", "He", "She", "It", "Isn", "Don", "Can", "Won", "Doesn", "Didn", "Aren", "Wasn"):
            continue
        before = text[:m.start()].rstrip(" \t*_\"'\u201c\u2018([")
        first = not before or not (before[-1].isalnum() or before[-1] in ",)%'\u2019" or is_token(before[-1]))
        special = bool(re.search(r"[a-z][A-Z]|[A-Z]{2}|\d", base))
        if len(base) > 5 and base.isalpha() and base.isupper() and not re.search(r"[a-z]", line_at(text, m.start())):
            continue  # A heading in capitals, not an abbreviation
        if first and not special and (re.search(r"(?:ing|ed|ly)$", base) or re.match(r" (?:the|an?|your|this|these|it|them|all|any)\b", text[m.end():m.end() + 8])):
            continue  # `Whisk the eggs` begins with an order and not with a name
        found[base] = found.get(base, True) and first and not special
    return found


def sentences(text):
    text = re.sub(r"^[ \t]*(?:#{1,6}|[-*+\u2022]|\d+[.)]|>|\|)[ \t]*", "\n", text, flags=re.M)
    text = re.sub(r"(?<=[^\n]{45})(?<![.!?:])[ \t]*\n(?=([^\W\d_]))", lambda m: " " if m[1].islower() else m[0], text)  # Lines that were cut at a width, as in mails
    out = []
    for block in text.split("\n"):
        out += [s.strip() for s in re.split(r"(?<=[.!?\u3002\uff01\uff1f])[\"\u201d')\]]?\s+(?=[\"\u201c'(\[]?[^\W\d_a-z]|[\d\U000f0000-\U000ffffd])", block) if re.search(r"[^\W_]", s)]
    return out


def stem(w):
    w = re.sub(r"['\u2019]s$", "", w.lower())
    for end in ("ations", "ation", "ingly", "ings", "ing", "edly", "ied", "ies", "ed", "es", "ly", "ment", "s"):
        if w.endswith(end) and len(w) - len(end) > 3:
            w = w[:-len(end)]
            break
    return w[:-1] if len(w) > 5 and w[-1] in "ey" or len(w) == 5 and w[-1] == "e" else w  # smoke: smoking


def shapes(w):
    ends = ("", "s", "d") if w[-1] == "e" else ("", "s", "ing") if w[-1] == "y" else ("", "s", "es", "ed", "ing", w[-1] + "ed", w[-1] + "ing")
    return {stem(w + end) for end in ends} | {stem(w[:-1] + end) for end in {"e": ("ing",), "y": ("ies", "ied")}.get(w[-1], ())}


ALIKE = [set().union(*map(shapes, row)) for row in PLAINER]
SAME = {}  # Every shape of such a word: the first one of its row
for row_, shapes_ in zip(PLAINER, ALIKE):
    for shape_ in shapes_:
        SAME.setdefault(shape_, stem(row_[0]))
PRAISED = {stem(w) for w in PRAISE}


def core(w):
    """A word without its ending, and one word for all that mean the same: `sent` and `forwarding` are both `send`."""
    return SAME.get(stem(w), stem(w))


words_of = lambda sentence: [w for word in WORD.findall(PADDING.sub(" ", sentence)) for w in word.split("-")]  # Case-by-case: case by case


def content(sentence):
    """The words that carry the message, and the facts in the sentence."""
    return {core(w) for w in words_of(sentence) if w.lower() not in FILLER and len(w) > 1 and not re.search(r"n['\u2019]t$", w)} | {c for c in sentence if is_token(c)}


def weigh(words):
    return sum(2 if is_token(w) else 1 for w in words)  # A fact counts twice


def share_of(words, theirs):
    """How much of these words the others have. Praise does not count."""
    words = words - PRAISED or words
    return weigh(words & theirs) / weigh(words) if words else 0.0


class Pool:
    """The sentences of one text, with a register of their words, so that long documents stay quick."""

    def __init__(self, text):
        self.rows, self.limits = [(s, content(s)) for s in sentences(text)], collections.defaultdict(dict)
        for s, _ in self.rows:
            for i, c in enumerate(s):
                if is_token(c):
                    self.limits[c].setdefault(limit(s, i)[0], s)
        self.all = set().union(*(w for _, w in self.rows)) if self.rows else set()
        self.sizes, self.places = [weigh(w) for _, w in self.rows], collections.defaultdict(list)
        self.lengths = [sum(not is_token(w) for w in words) for _, words in self.rows]
        for i, (_, words) in enumerate(self.rows):
            for w in words:
                self.places[w].append(i)

    def within(self, words):
        """The sentences that say a part of a longer one: most of their words stand in it."""
        got = collections.Counter(i for w in words for i in self.places.get(w, ()))
        return [self.rows[i][0] for i, n in got.items() if n > 2 and n >= len(self.rows[i][1]) * .6][:5]

    def match(self, words):
        """(closest sentence or None, how much of the words it has, that sentence and all others that say a part of the same, as one text)"""
        got, size = collections.Counter(), weigh(words)
        for w in words:
            points = 2 if is_token(w) else 1
            for i in self.places.get(w, ()):
                got[i] += points
        if not got:
            return None, 0.0, ""
        best = min(got, key=lambda i: (-got[i], self.sizes[i], i))
        signs = [w for w in words if is_token(w)][:50]
        near = sorted(i for i, n in got.items() if i == best or n >= size * 0.4 or n >= self.sizes[i] * 0.6 or n > 3 and any(w in self.rows[i][1] for w in signs))
        return self.rows[best][0], got[best] / size, " . ".join(self.rows[i][0] for i in near[:12])


def limit(sentence, i):
    """(what the words around the number at this place make of it, the word in front that does it)"""
    ahead, behind = sentence[max(i - 60, 0):i], sentence[i + 1:i + 20]
    if RANGE[1].search(ahead[-20:]) or RANGE[0].search(ahead[-20:]) or RANGE[0].match(behind):  # 2 to 5 is at least 2 and at most 5
        return LIMITS[RANGE[1].search(ahead[-20:]) is not None][0], "between"
    ahead = re.sub(r"(?:[\s,(]|[\U000f0000-\U000ffffd]|\b(?:at|on|the)\b)+$", " ", ahead)
    for k, (kind, front, _) in enumerate(LIMITS):
        m = front.search(ahead)
        word = m["word"].lower() if m else ""
        if word and (word != "by" or DAY.match(KEY_OF[sentence[i]])):  # "by two weeks" is an amount
            no = TURNS.search(ahead[:m.start()])
            turned = no and (" " not in no[0].strip() or word not in ("by", "before", "after", "until", "till", "from", "since"))
            return LIMITS[1 - k][0] if turned else kind, word
    return next(((kind, "") for kind, _, after in LIMITS if after.match(behind)), ("", ""))


def marks(pattern, text):
    """How often a kind of word occurs, close neighbours counted once: "may possibly" is one doubt."""
    count, last = 0, 0
    for m in re.finditer(pattern, text, re.I):
        between = text[last:m.start()]
        count += not count or len(between) > 25 or bool(re.search(r"[\U000f0000-\U000ffffd,;]|\band\b", between))  # `about 20 minutes and probably` are two
        last = m.end()
    return count


def order(sentence):
    """(what comes first, what comes later) for a sentence with before or after in it."""
    m = re.match(r"(?i)\s*(before|after|once)\s+(?!each\b|every\b)([^,]{3,160}),\s*(.{3,200})", sentence) or re.match(r"(?i)(.{3,200}?)\s*,?\s+(before|after|then)\s+(?!each\b|every\b)(.{3,200})", sentence)
    if not m:
        return None
    if m.group(1).lower() in ("before", "after", "once"):
        sooner, later = (m.group(3), m.group(2)) if m.group(1).lower() == "before" else (m.group(2), m.group(3))
    else:
        sooner, later = (m.group(1), m.group(3)) if m.group(2).lower() in ("before", "then") else (m.group(3), m.group(1))
    a, b = content(sooner), content(later)
    return (a - b, b - a) if a - b and b - a else None


def how_many(text):
    text = re.sub(r"\bnot (?:all|every\w*|always|entirely|fully|completely)\b", " some ", text, flags=re.I)
    return {name for name, pattern in HOW_MANY if re.search(pattern, text, re.I)}


def twin(sentence, words, pool):
    """The sentence that says the same with the same words, apart from the numbers in it: (sentence, its words). None if there is no such sentence.
    Of several that are alike, such as the lines of a price list, it is the one with the same names and numbers."""
    plain, got = {w for w in words if not is_token(w)}, collections.Counter()
    for w in plain:
        got.update(pool.places.get(w, ()))
    if not got:
        return None
    shares = {i: 2 * n / (len(plain) + pool.lengths[i]) for i, n in got.items()}
    share = max(shares.values())
    top = {i for i, x in shares.items() if x > share - .01}
    near = {min(top), *itertools.islice((i for w in words if is_token(w) for i in pool.places.get(w, ()) if i in top), 50)}
    spelt = lambda s: set(re.findall(r"[^\W_]+", s))
    best = max((len(spelt(sentence) & spelt(pool.rows[i][0])), len(words & pool.rows[i][1]), -i) for i in near)[2]
    return pool.rows[-best] if share >= .5 and (got[-best] > 1 or pool.lengths[-best] == len(plain)) else None


def turned(s, words, now, was, pair, reported):
    """What may have been turned round or exchanged between a sentence and the one that says the same in the rewrite."""
    out, found = [], twin(s, words, now)
    short = not found and now.match(words)  # `We open at 9:00` and `We close at 9:00` have only the time in common
    found = (short[0], content(short[0])) if short and short[1] >= .5 else found
    for i, c in enumerate(s):
        kind, word = limit(s, i) if is_token(c) else ("", "")
        theirs = now.limits.get(c) if kind else None
        if not theirs or kind in theirs:
            continue
        if found and c in found[0]:
            theirs = {limit(found[0], found[0].index(c))[0]: found[0]}
        other = next((k for k, x in theirs.items() if k and any(not is_token(w) for w in words & content(x))), None)  # The same day in a sentence about something else is no limit of this one
        # Words such as `at least` are looked for in every sentence. These here are a limit only beside a number
        alone = word in ("by", "within", "over", "under", "above", "below") or word in ("before", "after") and DAY.match(KEY_OF[c])
        kept = found and re.search(rf"\b{word}\b|{MARKERS[kind]}|{MARKERS['a deadline']}", found[0], re.I)
        if other or alone and not kept:
            out.append(f"{kind} is {'now ' + other if other else 'gone'} (\"{word}\"): {pair(s, theirs[other or ''])}")
    if not found:
        return out + [row for t in now.within(words) for row in opposite(s, t, pair)][:1]
    t, theirs = found
    stems = lambda x: {stem(w) for w in re.findall(r"[^\W_]+", x)}
    here, there = names(s), names(t)
    gone, came = ({n: weak for n, weak in row.items() if not stems(n) <= other and core(n) not in said} for row, other, said in ((here, stems(t), theirs), (there, stems(s), words)))
    a, b = ([w for w in x - y if not is_token(w)] for x, y in ((words, theirs), (theirs, words)))
    one_word = len(a) == len(b) == 1
    alike = any(row & set(a) and row & set(b) for row in ALIKE)
    doubt = {(weak, came[n]) for name, weak in gone.items() if name not in reported for n in came}  # Any word at the start of a sentence looks like a name
    if (False, False) in doubt or max(len(a), len(b)) < 3 and (True, True) in doubt and not alike:
        out.append(f"another name ({', '.join(gone)} is now {', '.join(came)}): {pair(s, t)}")
    mine, others = (collections.Counter(c for c in x if is_token(c)) for x in (s, t))
    close = sum(not is_token(w) for w in words & theirs) > 2 or not a and not b
    if close and mine - others and others - mine and all(c in now.places for c in mine) and all(c in was.places for c in others):
        out.append(f"another number in the same sentence: {pair(s, t)}")
    if swapped(s, t, mine.keys() & others.keys(), words & theirs):
        out.append(f"two numbers may have changed places: {pair(s, t)}")
    elif (" by " in s) == (" by " in t) and swapped(s, t, here.keys() & there.keys(), words & theirs):
        out.append(f"two names may have changed places: {pair(s, t)}")
    same = any(side.search(s) and side.search(t) for sides in OPPOSITES for side in sides)
    other = opposite(s, t, pair)
    if other:
        return out + other
    if one_word and not gone and not same and not short:
        x, y = a[0], b[0]
        first, second = ([w.lower() for w in words_of(sentence)] for sentence in (s, t))
        i, k = next(i for i, w in enumerate(first) if core(w) == x), next(i for i, w in enumerate(second) if core(w) == y)
        elsewhere = x in now.all or y in was.all
        if first[:i] + first[i + 1:] == second[:k] + second[k + 1:] and not elsewhere and x[:3] != y[:3] and not alike:
            out.append(f"another word (\"{first[i]}\" is now \"{second[k]}\"): {pair(s, t)}")  # And nothing else, so it was changed on purpose
    return out


def opposite(s, t, pair):
    """A word in one sentence whose opposite stands in the other one, as one line."""
    for sides in OPPOSITES:
        one, two = ({n: side.search(x)[0] for n, side in enumerate(sides) if side.search(x)} for x in (s, t))
        if one and two and not one.keys() & two.keys():
            said_no = [bool(re.search(MARKERS["a negation"], sides[min(hit)].sub(" ", x), re.I)) for x, hit in ((s, one), (t, two))]
            if said_no[0] == said_no[1]:  # `not open` and `closed` are the same
                return [f"a word of another meaning (\"{one[min(one)]}\" is now \"{two[min(two)]}\"): {pair(s, t)}"]
    return []


def swapped(s, t, items, common):
    """Whether two numbers or names have changed places: each of them stands with the words that were beside the other."""
    def beside(sentence):
        out = collections.defaultdict(set)
        for clause in re.split(r"[,;:()]|\b(?:and|but|or|while|whereas)\b", sentence):
            last, words = "", set()
            for w in re.findall(r"[\U000f0000-\U000ffffd]|[^\W_]+(?:[-'\u2019&][^\W_]+)*|$", clause):
                if w in items or not w:
                    out[last] |= words | {"after " + x for x in words}
                    out[w] |= words | {"before " + x for x in words}
                    last, words = w, set()
                elif core(w) in common or w in ("of", "from", "to", "than"):  # 3 of 12, from 5 to 7
                    words.add(core(w))
        return out
    if len(items) < 2:
        return False
    a, b = beside(s), beside(t)
    return any(len(a[x] & b[y]) > len(a[x] & b[x]) and len(a[y] & b[x]) > len(a[y] & b[y]) for x, y in itertools.combinations(sorted(items)[:50], 2))


# ---------- check ----------

def compare(before, after):
    """Lists of lines: lost, added, worth a look, dropped without a fact, kept."""
    old, new = Facts(before), Facts(after)
    align(old, new)
    lost, added, look, dropped, kept = [], [], [], [], []
    for kind in dict.fromkeys(kind for kind, _ in EXACT):
        # The same thing said twice before and once now is no loss
        gone = [k for k in old.exact[kind] if k not in new.exact[kind] and (kind not in ("file or path", "reference") or k not in after)]
        extra = [k for k in new.exact[kind] if k not in old.exact[kind] and k not in before]
        lost += [f"{kind}: {clip(old.shown[TOKENS[kind, k]], 120)}" for k in gone]
        added += [f"{kind}: {clip(new.shown[TOKENS[kind, k]], 120)}" for k in extra]
        if old.exact[kind]:
            n = len(old.exact[kind])
            kept.append(f"{n - len(gone)} of {n} " + {"file or path": "files and paths", "e-mail address": "e-mail addresses", "code": "code pieces"}.get(kind, kind + "s"))
    gone, came = ([k for k in x.numbers if k not in y.numbers] for x, y in ((old, new), (new, old)))
    lost += [f"number or date: {old.said[k]}" for k in gone]
    added += [f"number or date: {new.said[k]}" for k in came]
    measures = [(k, old.units.get(k, {}), new.units.get(k, {})) for k in old.numbers if k in new.numbers]
    for k, x, y in measures:  # 5 euros and 5 mg are now 5 euros and 5 g
        a, b = ([u for u in one if u not in two and not (u[0] == "\u00b0" and "\u00b0" in (u, *(v for v in two if v[0] == "\u00b0")))] for one, two in ((x, y), (y, x)))  # 5 degrees can be 5 \u00b0C
        lost += [f"unit: {x[a[0]]} is now {y[b[0]]}"] if a and b else []
    if old.numbers:
        kept.append(f"{len(old.numbers) - len(gone)} of {len(old.numbers)} numbers and dates")
    flat = lambda t: re.sub(r"[\s\u2018\u2019'\"\u201c\u201d*_]+", " ", t).strip(" .,;:!?").lower()
    was_flat, now_flat = flat(before), flat(after)
    gone = [q for q in dict.fromkeys(old.quotes[:2000]) if flat(old.show(q))[:140] not in now_flat]
    lost += [f"quote: \"{clip(old.show(q), 120)}\"" for q in gone]
    added += [f"quote: \"{clip(new.show(q), 120)}\"" for q in dict.fromkeys(new.quotes[:2000]) if flat(new.show(q))[:140] not in was_flat]
    if old.quotes:
        kept.append(f"{len(set(old.quotes)) - len(gone)} of {len(set(old.quotes))} quotes")
    have, had = ({w.lower() for w in re.findall(r"[^\W_]+", t)} for t in (after, before))
    parts = lambda n: [p.lower() for p in re.findall(r"[^\W_]+", n)]
    old_names, new_names = names(old.plain), names(new.plain)
    missing = [n for n, weak in old_names.items() if not weak and not all(p in have for p in parts(n))]
    lost += [f"name or term: {n}" for n in missing]
    added += [f"name or term: {n}" for n, weak in new_names.items() if not weak and not all(p in had for p in parts(n))]
    sure = [n for n, weak in old_names.items() if not weak]
    if sure:
        kept.append(f"{len(sure) - len(missing)} of {len(sure)} names and terms")

    known = set(sure) | {n for n, weak in new_names.items() if not weak}
    was, now = Pool(old.plain), Pool(new.plain)
    pair = lambda s, t: f"{old.show(s)}  ->  {new.show(t)}"
    for k, x, y in measures:
        if x and not y:
            s, t = (next((s for s, _ in pool.rows if TOKENS["number", k] in s), "") for pool in (was, now))
            clear = re.search(TOKENS["number", k] + r"\s+(?:of age|old)\b", s) or re.search(r"\b(?:other|remaining|last|next|rest)\s+" + TOKENS["number", k], t, re.I)  # Over 12, the other 4
            later = "|".join(re.escape(w) + "s?" for w, name in UNITS.items() if name in x and w.isalpha())  # Four ten-hour days
            clear = clear or later and re.search(TOKENS["number", k] + rf"[^.;,]{{0,25}}\b(?:{later})\b", t, re.I)
            if not clear and not any(x.keys() & new.units.get(KEY_OF[c], {}).keys() for c in t if is_token(c)):  # 9 euros instead of 6
                look.append(f"the unit is gone ({old.said[k]} is now {new.said[k]}): {pair(s, t)}")
    untouched = {s for s, _ in was.rows} & {s for s, _ in now.rows}
    for s, words in was.rows:
        if not words or s in untouched or s.endswith("|"):  # The rows of tables are compared in shape
            continue
        look += turned(s, words, now, was, pair, set(missing))
        plain = IDIOMS.sub(" ", PADDING.sub(" ", s))
        match, share, around = now.match(words)
        if match is None or share_of(words, now.all) < 0.3:
            solid = (any(is_token(w) and w not in now.all for w in words) or any(n in sure for n in names(s)) or
                     any(re.search(STRONG[k], plain, re.I) for k in STRONG if k not in ("a rank", "a duty", "a doubt")))
            if WARNING.search(plain) and not FEELING.search(plain) and len(words) > 1:
                lost.append(f"warning or duty: {old.show(s)}")
            elif len(words) > 1 or solid:
                (look if solid else dropped).append(f"this may have been dropped: {old.show(s)}" if solid else old.show(s))
            continue
        if share < 0.3:
            continue
        other = IDIOMS.sub(" ", around)
        arrow = pair(s, match)
        imperative = core(match.split()[0].strip("*_\"'")) in words or ORDERS.match(match)
        says = {kind: other for kind in STRONG}
        if re.search(r"\bonly\b", plain, re.I):  # It was there before, so it does not say `not` now. But `only after` can be `not before`
            says["a negation"] = re.sub(r"\bonly\b", " ", other, flags=re.I)
            says["a condition"] += " if" * bool(re.search(STRONG["a negation"], other, re.I) and not re.search(STRONG["a negation"], plain, re.I))
        says["a condition"] += " if" * ("?" in around)  # Samples that cannot wait? Talk to Yusuf
        limits = [(c, limit(s, i)[0]) for i, c in enumerate(s) if is_token(c)]
        settled = any(kind for _, kind in limits) and all(kind in now.limits.get(c, ()) for c, kind in limits if kind)  # `no more than 5` and `at most 5`
        for kind, strong in STRONG.items():
            m = re.search(strong, plain, re.I)
            if m and kind in ("a doubt", "a negation") and 0 < len(re.findall(MARKERS[kind], says[kind], re.I)) < marks(strong, plain):
                look.append(f"{kind} is gone, there were {marks(strong, plain)}: {arrow}")
            if settled and kind in ("a lower limit", "an upper limit", "a deadline"):
                continue
            if not m or re.search(MARKERS[kind], says[kind], re.I) or s.endswith("?") and kind in ("a doubt", "a duty", "a plan or an attempt") or kind == "a duty" and imperative:
                continue
            look.append(f"{kind} is gone (\"{m.group(0).strip(' ,;:.-') }\"): {arrow}")
        mine, theirs = how_many(plain), how_many(other)
        if mine and theirs and not mine & theirs or mine & {"most", "some"} and not theirs and not re.search(MARKERS["a doubt"], other, re.I):
            look.append(f"how many or how much has changed: {arrow}")
        if re.search(r"\b(?:unless|except)\b", plain, re.I) and not re.search(r"\b(?:unless|except\w*|not|no|other than|but|only)\b|n['\u2019]t\b", other, re.I):
            look.append(f"the condition may be the opposite now: {arrow}")
        if re.search(r"\bunless\b", other, re.I) and re.search(r"\bif\b", plain, re.I) and not any(re.search(r"\b(?:not|no|never|cannot)\b|n['\u2019]t\b", x, re.I) for x in (plain, other)):
            look.append(f"the condition may be the opposite now: {arrow}")
        if re.search(_MUST, plain, re.I) and not re.search(DUTY, other, re.I) and re.search(r"\b(?:should|can|could|may|might|recommended|ideally|try to)\b", other, re.I):
            look.append(f"a duty is weaker now: {arrow}")
        if s.endswith("?") and share > 0.6 and "?" not in around and not imperative and not re.search(r"\b(?:please|tell|let|say|decide|whether|question)\b", other, re.I):
            look.append(f"a question became a statement: {arrow}")
        doer = next((w for w in WORD.findall(PADDING.sub(" ", s)) if w.lower() not in FILLER and len(w) > 1 and w[-2:] != "ly"), "")
        if doer and not re.match(r"(?:As|In|On|At|During|After|Before|For|With|To|By|If|When|Once|Since|While|Until|From|Under)\b", s) and core(doer) not in now.all and re.search(PASSIVE, match) and not re.search(PASSIVE, s) and " by " not in match and not (WE.search(s) and WE.search(match)):
            look.append(f"who did it is gone (\"{doer}\"): {arrow}")
        first, second = order(s), order(match)
        if first and second:
            same = len(first[0] & second[0]) + len(first[1] & second[1])
            no = [bool(re.search(STRONG["a negation"], x, re.I)) for x in (s, match)]  # Only after the frost: not before the frost
            if len(first[0] & second[1]) + len(first[1] & second[0]) > same and no[0] == no[1]:
                lost.append(f"order: {arrow}")
        mine, theirs = ([n for n in names(x) if n in known] for x in (s, match))
        if len(mine) > 1 and sorted(mine) == sorted(theirs) and mine[0] == theirs[-1] and mine[-1] == theirs[0] and not re.search(r"\b(?:by|from|and|with|was|were|been|gets?|receives?|or)\b", s + " " + match, re.I):
            look.append(f"who does what may be turned round: {arrow}")
        for row in re.findall(r"(?<!\w)((?:[^,;.:()]{2,60}, ){1,8}[^,;.:()]{0,60}?\b(?:and|or) [^,;.:()]{2,60})", s):
            opener = WORD.match(row) if s.startswith(row) else None
            if opener and opener[0].lower() in COMMON - {"the", "a", "an", "our", "your", "my"}:  # `Next, press the button and wait` is no list of three
                row = row.partition(", ")[2] if row.count(", ") > 1 else ""
            for item in re.split(r", (?:and |or )?| and | or ", row):
                thing = content(item)
                if thing and not thing & now.all and not thing & PRAISED:
                    look.append(f"one part of a list is gone (\"{clip(old.show(item), 60)}\"): {arrow}")

    for s, words in now.rows:
        if s in untouched or s.endswith("|"):
            continue
        plain = IDIOMS.sub(" ", s)
        match, share, around = was.match(words)
        overlap = share_of(words, was.all)
        promise = PROMISE.search(s) or re.search(r"\b(?:will|won['\u2019]t|shall)\b", s, re.I)
        if words and overlap < 0.4 and (len(words) > 3 or promise or any(is_token(w) for w in words)):
            added.append(f"{'promise or offer' if promise else 'statement'}: {new.show(s)}")
        elif PROMISE.search(s) and not PROMISE.search(around) and not re.search(r"\b(?:will|shall)\b|\b(?:I|we)(?: could| would|['\u2019]d)\b", around):
            added.append(f"promise or offer: {new.show(s)}")
        elif match is not None and share >= 0.4:
            around = IDIOMS.sub(" ", around)
            m = re.search(STRONG["a negation"], plain, re.I)
            repaired = m and plain[m.start():].lower().startswith("no longer") and re.search(r"\b(?:fix|resolv|correct|remov|drop|stop|end|discontinu)|\bused to\b", around, re.I)
            if m and not repaired and m[0].lower() not in ("instead of", "rather than") and not re.search(MARKERS["a negation"], around, re.I):
                look.append(f"a negation is new (\"{m.group(0)}\"): {old.show(match)}  ->  {new.show(s)}")
            m = re.search(CAUSE, plain, re.I)
            if m and not re.search(REASON, around, re.I):
                look.append(f"a cause is new (\"{m.group(0)}\"): {old.show(match)}  ->  {new.show(s)}")
    for name, pattern in (("a feeling or an apology", FEELING), ("a first person who was not there", FIRST), ("a we that was not there", WE)):
        if not pattern.search(before):
            open_ = lambda words: re.search(PASSIVE, was.match(words)[0] or "")  # It did not say who, as in `17 points were completed`
            hit = next((s for s, words in now.rows if pattern.search(s) and not (pattern is WE and open_(words))), None)
            if hit:
                (look if pattern is WE else added).append(f"{name}: {new.show(hit)}")
    shape(before, after, lost, look)
    unique = lambda rows: list(dict.fromkeys(rows))
    return unique(lost), unique(added), together(look), unique(dropped), kept


def together(rows):
    """One line for each pair of sentences, with all that may have changed between them."""
    found = collections.OrderedDict()
    for row in rows:
        what, _, sentences = row.partition(": ") if "  ->  " in row else (row, "", "")
        found.setdefault(sentences or row, []).append(what)
    return [", ".join(dict.fromkeys(what)) + (f": {sentences}" if sentences != what[0] else "") for sentences, what in found.items()]


def hide(*texts):
    """The texts with a mark instead of every secret. The same secret has the same mark in both, so a changed one is noticed and none is printed."""
    marks, out = {}, []
    for text in texts:
        parts, at = [], 0
        for first, end, kind, _ in secrets(text):
            secret = text[first:end].rstrip(".:?")  # The end of the sentence
            parts += [text[at:first], marks.setdefault(secret, f"[hidden: {kind} {len(marks) + 1}]")]
            at = first + len(secret)
        out.append("".join(parts) + text[at:])
    for secret in sorted((x for x in marks if len(x) > 7 or not x.isalpha() and not x.isdigit()), key=len, reverse=True):
        found = re.compile(r"(?<!\w)" + re.escape(secret) + r"(?!\w)")  # Also where no word beside it tells that it is one
        out = [found.sub(lambda m: marks[secret], text) if secret in text else text for text in out]
    return out


def cmd_check(a):
    texts = [load(a.before), load(a.after)]
    before, after = hide(*texts)
    lost, added, look, dropped, kept = compare(before, after)
    for title, rows in (("LOST", lost), ("ADDED, not in the original", added), ("LOOK AT THESE, the meaning may have changed", look)):
        if rows:
            print(f"{title} ({len(rows)})")
            for r in rows[:40]:
                print(clean(mask("- " + r)))
            if len(rows) > 40:
                print(f"- and {len(rows) - 40} more")
    if dropped:
        print(clean(mask(f"LEFT OUT, no number, name or limit in them ({len(dropped)}): " + " / ".join(clip(d, 70) for d in dropped[:6]) + (" / ..." if len(dropped) > 6 else ""))))
    print("KEPT: " + ("; ".join(kept) if kept else "there was no number, name, link or quote to keep"))
    count = lambda t: len(re.findall(r"\w+(?:['\u2019-]\w+)*", t))
    print(f"LENGTH: {count(texts[0])} words before, {count(texts[1])} after")
    for line in rhythm(before, after):
        print(line)
    if not lost and not added and not look:
        print("No fault found. Compared: numbers, units, dates, names, links, code, quotes and small words such as not, by, only and may. "
              "Not compared: other words in a sentence that was rewritten, who does what, tone and what is only implied. Read both texts for those.")
    return 1 if lost or added else 0


HABITS = [  # Habits that readers and measurements connect with machine text. One is nothing, a habit is
    ("groups of three", re.compile(r"\b[\w-]+(?: [\w-]+){0,2}, [\w-]+(?: [\w-]+){0,2},? and [\w-]+")),
    ("not this but that", re.compile(r"\bnot (?:just|only|merely|simply|about)\b[^.!?\n]{2,80}|\b(?:is|are|was)(?:n['\u2019]t| not) [^.,;\n]{2,60}[,;.\u2014\u2013-]+ ?(?:it|that|they)['\u2019](?:s|re)\b|\brather than (?:just|simply|merely)\b", re.I)),
    ("announcements", re.compile(r"\b(?:here(?:['\u2019]s| is) (?:the|what|why|how|where)|the (?:best|hard|hardest|real|key|good|bad|interesting|surprising|tricky|important|honest) (?:part|thing|news|question|problem|answer|truth)(?= is|:|\?)|let that sink in|"
                                 r"the (?:result|catch|twist|takeaway|upshot|bottom line)(?=\?|:| is)|why (?:it|this|that) matters|(?:this|that|it) matters\b|looking ahead|make no mistake|the point is)", re.I)),
    ("closing sayings", re.compile(r"(?:^|(?<=[.!?] ))(?:and that|that|this|it)(?:['\u2019]s| is| was) (?:what|why|how|the (?:whole |real )?(?:point|difference|beauty|win|power|magic|kind))[^.!?\n]{0,80}[.!?](?=\s*(?:\n|$))|\b(?:in the end|at the end of the day|ultimately)\b", re.I | re.M)),
    ("stock praise", re.compile(r"\b(?:" + "|".join(sorted(PRAISE, key=len, reverse=True)) + r")\b", re.I)),
    ("dashes that join parts of sentences", re.compile(r"(?<=[\w,.)\"\u201d'\u2019*`])(?: ?\u2014 ?| (?:--|\u2013) )(?=[^\W\d]|[\"\u201c'\u2018(*`])")),
    ("leftovers of a chat", re.compile(r"\b(?:great|good|excellent) question!|\byou['\u2019]re absolutely right\b|\bI hope this (?:helps|e-?mail finds you)\b|\bas (?:an AI\b|of my last (?:update|training)|a language model)|"
                                       r"\b(?:certainly|sure|absolutely|of course)! (?:here|I)\b|\b(?:let me know if you['\u2019]d like|would you like|want) me to (?:turn|expand|adjust|elaborate|refine|tweak|rewrite|shorten|dive|go deeper)\b|"
                                       r"\bhere['\u2019]s (?:a|the|your) (?:quick |brief |short |revised |updated |polished |improved )?(?:summary|breakdown|overview|version|draft|rewrite)\b", re.I)),
    ("pictures in front of headings and points", re.compile(r"(?m)^[ \t]{0,3}(?:#{1,6}|[-*+]|\d{1,2}[.)])[ \t]+(?:\*\*)?[\u2600-\u27bf\U0001f300-\U0001faff]")),
    ("labels that the text repeats", re.compile(r"(?mi)^[ \t]*(?:[-*+]|\d{1,2}[.)])[ \t]+\*\*([^*:\n]{3,40}):?\*\*:?[ \t]+(?:(?:the|your|our|its?) )?\1\b")),
    ("claims without a source", re.compile(r"\b(?:studies|research|experts|many (?:people|experts|teams)|surveys|data|evidence) (?:show|shows|say|says|suggest|suggests|agree|believe|indicates?|has shown)\b", re.I)),
]


def evenness(text):
    """Spread of the sentence lengths, or None for a short text. People vary more: about 0.6 and up."""
    sizes = [len(WORD.findall(s)) for s in sentences(re.sub(r"^(?:```|~~~)[\s\S]*?^(?:```|~~~)", "", text, flags=re.M)) if len(WORD.findall(s)) > 1]
    if len(sizes) < 8:
        return None
    mean = sum(sizes) / len(sizes)
    return (sum((n - mean) ** 2 for n in sizes) / len(sizes)) ** 0.5 / mean


def rhythm(before, after):
    out = []
    counts = [(name, len(p.findall(before)), len(p.findall(after))) for name, p in HABITS]
    counts = [c for c in counts if c[1] or c[2]]
    if counts:
        out.append("HABITS, before and after: " + "; ".join(f"{n} {x} to {y}" + (" (more than before)" if y > x else "") for n, x, y in counts))
    x, y = evenness(before), evenness(after)
    if x and y and y < 0.5 and y < x - 0.05:
        out.append(f"RHYTHM: the sentences are more alike in length now ({x:.2f} to {y:.2f}). Join two, cut one short, leave one long")
    mine = [len(FIRST.findall(t)) + len(WE.findall(t)) for t in (before, after)]
    if mine[0] > 5 and mine[1] < mine[0] * 0.67:
        out.append(f"VOICE: I, we and my went from {mine[0]} to {mine[1]}. The writer may be disappearing")
    return out


def cmd_tells(a):
    text = mask(load(a.file), True)
    words = max(len(WORD.findall(text)), 1)
    code = [m.span() for m in EXACT[0][1].finditer(text)]
    found, single = 0, []
    for name, pattern in HABITS:
        hits = [m for m in pattern.finditer(text) if not any(x <= m.start() < y for x, y in code)]
        often = len(hits) > 1 + name.startswith("dashes") and len(hits) * 1000 / words > {"groups of three": 6, "stock praise": 3}.get(name, 10 if name.startswith("dashes") else 1.5) \
            or name in ("claims without a source", "leftovers of a chat") and hits
        if hits and often:
            found += 1
            print(clean(f"- {name}, {len(hits)} times: " + "; ".join(f"line {text.count(chr(10), 0, m.start()) + 1} \"{clip(m.group(0), 50)}\"" for m in hits[:6]) + (" ..." if len(hits) > 6 else "")))
        elif hits and name != "groups of three" and not name.startswith("dashes"):
            single.append(clean(f"{name}, line {text.count(chr(10), 0, hits[0].start()) + 1} \"{clip(hits[0].group(0), 50)}\""))
    if len(single) > 1:                          # one alone is nothing, two different ones are worth a look
        found += 1
        print("- once each: " + "; ".join(single))
    even = evenness(text)
    if even is not None and even < 0.42:
        found += 1
        print(f"- even rhythm: the sentences have nearly the same length (spread {even:.2f}, people are at about 0.6 and up)")
    stories = [s for s in sentences(text) if re.search(r"\b(?:I|we) (?:\w+ )?(?:remember|spent|learned|once|used to|still remember|was sitting|stood)\b|\blast (?:week|month|winter|spring|summer|autumn|year|january|february|march|april|may|june|july|august|september|october|november|december)\b", s, re.I)]
    for s in stories[:4]:
        print(clean(f"- a story or result to confirm with the writer: \"{clip(s, 100)}\""))
    if not found and not stories:
        print("Nothing stands out. Leave the text as it is, apart from what the user asked for.")
    print(f"({words} words. These are habits and no proof: people do all of them too. The lists are for English.)")
    return 0


def shape(before, after, lost, look):
    """Markdown structure that a rewrite should not lose by accident."""
    head = lambda t: re.match(r"\ufeff?---\r?\n[\s\S]{0,20000}?\r?\n---\r?\n", t)
    lines = lambda t: [x.rstrip() for x in head(t).group(0).split("\n") if x.strip()] if head(t) else []
    if lines(before) and lines(before) != lines(after):
        lost.append("the settings block at the top of the file was changed or removed")
    rows = lambda t: [" | ".join(c.strip() for c in row.strip().split("|")).strip() for row in re.findall(r"^\s*\|.*\|\s*$", t, re.M) if re.search(r"[^\s|:-]", row)]
    was, now = rows(before), rows(after)
    if len(was) > len(now):
        look.append(f"a table lost rows: {len(was)} before, {len(now)} after")
    look += [f"a row of a table has changed: {clip(x, 150)}  ->  {clip(y, 150)}" for x, y in zip([r for r in was if r not in now], [r for r in now if r not in was])]
    greek = lambda t: collections.Counter("cyrillic" if "\u0400" <= c <= "\u04ff" else "arabic" if "\u0600" <= c <= "\u06ff" else "indic" if "\u0900" <= c <= "\u0dff" else
                                          "east asian" if "\u3040" <= c <= "\u9fff" or "\uac00" <= c <= "\ud7af" else "latin" for c in t if c.isalpha()).most_common(1)
    x, y = greek(before), greek(after)
    if x and y and x[0][0] != y[0][0]:
        lost.append(f"the language: {x[0][0]} script before, {y[0][0]} after")


def load(name):
    text = piped() if name == "-" else read_text(name)
    if text is None:
        sys.exit(f"This file could not be read as text: {name}")
    return text.replace("\r\n", "\n")


def main():
    setup()
    p = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    sub = p.add_subparsers(dest="what", required=True)
    s = sub.add_parser("check")
    s.add_argument("before")
    s.add_argument("after")
    s = sub.add_parser("tells")
    s.add_argument("file")
    a = p.parse_args()
    return {"check": cmd_check, "tells": cmd_tells}[a.what](a)


if __name__ == "__main__":
    start(main)
