"""Stop hook of beast: a reply after a code change needs a check that passed, or has to say what was not checked.

It looks at the files first and at the words second. It speaks once in a turn, never in a loop, and stays silent whenever
it is not sure: no log, an unknown format, a check that is still running, or a fault of its own.
"""
import json
import os
import re
import subprocess
import sys
import time
from datetime import datetime
from pathlib import Path

TAIL = 12_000_000  # bytes of the session log that are read, from the end
WAIT = 0.4         # seconds before a second look, because the log is written late
EDITS = {"Write", "Edit", "MultiEdit", "NotebookEdit"}
# Programs that only look, move things, or fetch what is missing. They say nothing about whether the code works
LOOKS = set("""ls cat bat head tail less more grep egrep fgrep rg ag find fd tree pwd cd echo printf wc sort uniq cut tr diff cmp stat file du df which where type env date whoami hostname jq yq
git gh glab nl column basename dirname realpath readlink sleep true test [ sed awk mkdir touch cp mv rm rmdir del ln chmod chown export set unset source . tee ps top kill pkill killall taskkill pgrep lsof
tar zip unzip gzip gunzip open xdg-open start code cursor clear history wait pbcopy pbpaste xclip xsel clip apt apt-get brew choco winget dnf yum apk pip pip3 pipx gem nvm asdf mise direnv corepack ssh-add
get-content get-childitem select-string set-location write-output remove-item copy-item move-item new-item set-content add-content clear-content out-file stop-process gc gci sls""".split())
FETCH = re.compile(r"(?:npm|pnpm|yarn|bun|deno) (?:install|i|ci|add|remove|rm|uninstall|update|up|upgrade|outdated|ls|list|audit|init|link|cache|config|view|info|why|fund|dedupe|create)\b|yarn\s*$|"
                   r"(?:poetry|pipenv|conda|mamba|uv) (?:install|add|sync|lock|remove|update|list|show|venv|pip|python|init|export|env|cache|self)\b|(?:cargo) (?:add|update|fetch|install|remove|tree|search)\b|"
                   r"go (?:get|mod|install|env|version|list|work)\b|dotnet (?:add|restore|new|nuget|tool|list|sln)\b|(?:bundle|composer) (?:install|update|require|add)\b|mvn dependency|"
                   r"docker(?:-compose| compose)? (?:-\S+ )*(?:up|down|build|pull|push|ps|logs|images|start|stop|restart|rm|rmi|create|volume|network|login|tag)\b|"
                   r"(?:sudo )?(?:systemctl|service|launchctl) |(?:curl|wget|invoke-webrequest|iwr)\b(?!.*(?:localhost|127\.0\.0\.1|0\.0\.0\.0|\[::1\]|host\.docker\.internal|\$|\.local\b))", re.I)
ASKED = re.compile(r"\S+(?: \S+)? (?:--version|-V|-v|version|--help|-h|help)$|.* --(?:collect-only|co|listTests|list-tests|list|dry-run)\b.*")
OWN = re.compile(r"beast[\w-]*[/\\]+scripts[/\\]+(\w+)\.py[\"']?\s*(\w*)")
FORM = re.compile(r"\b(?:py_compile|compileall|(?:ba|z|da|k)?sh -n|actionlint|tsc|eslint|ruff|flake8|pylint|mypy|pyright|prettier|black|isort|gofmt|go vet|cargo (?:check|clippy|fmt)|dotnet (?:build|format)|bicep (?:build|lint)|"
                  r"terraform (?:validate|fmt|plan)|xcodebuild (?!.*\btest)\S.*\bbuild|(?:swift|flutter|ng|next|cmake --|msbuild\S*) ?build|gradlew? (?:\S+ )*(?:assemble\w*|compile\w*|build (?:\S+ )*-x test)|mvnw? (?:\S+ )*(?:compile|\S*-DskipTests|\S*-Dmaven\.test\.skip)|shellcheck|hadolint|yamllint|jsonlint|stylelint|node --check|npm run (?:lint|build|typecheck|format)|vite build|webpack|javac|make (?:build|lint)|helm (?:lint|template)|mix format)\b")
ALIVE = re.compile(r"\b(?:curl|wget|iwr|irm|http|invoke-\w+)\b[^|;&\n]*?(?://|\s)[\w.\[\]-]+(?::\d+)?/(?:(?:api|actuator|internal|v\d+)/){0,2}(health\w*|ready\w*|live(?:ness|z)?|ping|status|version)(?:\.json)?(?![\w/-])", re.I)  # Says only that a server is up
NO_CODE = re.compile(r"\.(?:csv|tsv|tex|bib|po|srt|vtt|log|ics|eml|drawio)$|(?:^|[/\\])\.(?:gitignore|gitattributes|editorconfig|mailmap|dockerignore)$", re.I)
CHECKS = re.compile(r"\b(?:tests?|pytest|unittest|jest|vitest|mocha|ava|tap|specs?|rspec|phpunit|e2e|playwright|cypress|check|verify|ci|build|tsc|tox|nox|ctest|bench)\b", re.I)  # A command in the background that will tell something

# ----- the words of the reply, one sentence at a time -----
NOT = r"(?:not|never|cannot|can['\u2019]?t|(?:did|do|does|have|has|had|was|were|is|are|could|would|wo|should)n['\u2019]?t|unable to|without|neither|nor|none|nothing|no(?! longer)|hardly|barely)"
OPEN = re.compile(rf"\b(?:{NOT}|if|once|until|unless|whether|how|why|what|the way|either|explain\w*|should|would|will|may|might|must|make sure|ensure|please|expect\w*|needs? to|has to|have to|had to|so that|in order|to (?:see|check|verify|confirm)|when|before|used to|"
                  r"aim\w*|try|trying|plan\w*|want\w*|hope\w*|claim\w*|says?|said|assum\w*)\b", re.I)
THING = r"(?:tests?|test ?suites?|suites?|specs?|checks?|assertions?|builds?|pipelines?|workflows?|lint(?:er)?)"
GOOD = r"(?:pass(?:es|ed|ing)?(?! (?:a|an|the|it|them|its|their|your|on|along|down)\b)|green|succeed(?:s|ed)?|successful(?:ly)?|ok|clean(?:ly)?)"
RESULT = re.compile(rf"\b{THING}\b[^\n]{{0,60}}?\b{GOOD}\b|\b(?:passes|passed|passing|green)\b (?:(?:all|the|every|both|your|our|its|on|for) ){{0,2}}(?:[\w-]+ ){{0,2}}{THING}\b|\b\d+ ?(?:/|of) ?\d+ (?:\w+ ){{0,2}}pass\w*|\b[1-9]\d* passed\b|"
                    r"(?:\b(?:is|are|was|were|been|now|fully|and|manually|thoroughly|successfully|tested)|[:,]) (?:verified|tested|confirmed)\b|^\W{0,6}(?:verified|tested)\b|\bI(?:['\u2019]ve| have| can)? (?:also |then |just )?(?:verified|tested|confirm(?:ed)?|"
                    r"(?:double-)?checked (?:it|that it|the (?:output|results?|page|response|numbers|totals|fix|change|behaviou?r|endpoint|app))|tried (?:it|them|both|all|each|that|the (?:fix|change|page|form|app|script|cases?))(?! (?:to|before|when|if)\b)|"
                    r"ran (?:it|them|all|both|every|tests|(?:the|your) (?:\w+ ){0,2}(?:tests?|suite|app|build|script|linter|pipeline|checks?)))\b|"
                    r"\bx\b(?:\s+(?:is|are|was) (?:now |still )?green\b|[^.!?;\n]{0,60}\b(?:passes|passed|pass)\b(?=\s*(?:$|[.!,;:)]|(?:now|again|too|as well|and)\b)))", re.I)  # `TestClose` is green again
FIXED = r"(?:fixed|resolved|solved|repaired)(?![- ](?:width|height|size|length|price|rate|value|position|order|number|port|set|list)\b)(?![^.\n]{0,40}\b(?:typos?|spelling|wording|grammar|indentation|formatting|import order|whitespace|punctuation|comments?)\b)"
DESCRIBES = r"(?:has|have|had|contains?|takes?|accepts?|exports?|uses?|includes?|lives?|sits?|shares?|reads?|names?|is called|are called|is named|are named|calls?|gets?|needs?|expects?|points?|refers?|rounds?|says?|explains?|documents?|lists?|mentions?|describes?|states?|pass(?:es)? (?:the|a|an|its|their)|different|part|in|on|at|under|a|an|the|there|also|only|\d+)\b"
STATE = re.compile(rf"\b(?:the|an?|every|all|each|it|they|this|these|both|you|users?|[a-z]+s)\b[^.!?\n]{{0,60}}?\b(?:now (?!{DESCRIBES})(?!and\b|but\b|with\b|so\b|i\b|we\b|run\b|\d)\w+|(?:is|are|can be) \w+(?:ed|en|wn) now\b|(?!\w+s (?:\w+ ){{0,4}}(?:different|called|named|same|shorter|longer) now)\w+s (?:\w+ ){{0,4}}now(?=[.!,;:]|$))|"
                   r"\bno longer (?!needed|used|necessary|required|relevant|supported|part|there|exists?|in use|rounds?|be\b|have\b|has\b|imports?|depends?|calls?|contains?|takes?)\w+|"
                   r"\b(?:is|are|does|do|can)(?: not|n['\u2019]?t) (?:\w+ ){1,3}any ?more\b|\bfrom now on\b", re.I)  # New behaviour, told as a fact: "an entry now keeps its place"
SCORE = re.compile(rf"\b([1-9]\d*) ?/ ?\1\b[^\n]{{0,20}}\b{GOOD}\b|\b[1-9]\d* (?:examples|tests|specs|assertions|runs)\b[^\n]{{0,30}}\bcleanly\b|^\W{{0,8}}Tests?\W{{1,4}}[1-9]\d* (?:passed|ok|green)\b", re.I)
SHOWN_LOG = re.compile(r"\b[1-9]\d* (?:tests? )?pass(?:ed|ing)\b|\b100% tests passed\b|^OK \(\d+ test|\btest result: ok\b|\bBUILD SUCCE(?:SS|EDED)|^\s*Tests:\s+[1-9]\d* passed", re.I | re.M)  # The end of a test run in a block of code
FORM_CLAIM = re.compile(r"\b(?:type|typing|lint\w*|compil\w*|syntax|build|format\w*|eslint|tsc|mypy|ruff)\b[^.!?\n]{0,20}\b(?:errors?|warnings?|problems?|complaints?|issues?|failures?)\b|\b(?:tsc|eslint|mypy|ruff|linter|compiler)\b|\b(?:compiles?|builds?|type-?checks?) (?:again|now|cleanly|fine|without)\b", re.I)
PAGES = r"in (?:the |a |your |both |my )?(?:browsers?|chrome|firefox|safari|(?:microsoft |ms )?edge(?! cases?\b)|simulator|emulator)(?!['\u2019]s|\w)"
BY_HAND = re.compile(rf"\b(?:work(?:s|ed|ing)?|look(?:s|ed)? (?:good|fine|right)|fine|ok|passes|passed|correct)\b[^.!?,;\n]{{0,25}}\b{PAGES}|\b{PAGES}[^.!?,;\n]{{0,25}}\b(?:works|worked|good|fine|right|ok|correct|passes|passed)\b|"
                     rf"\b(?:I|we)(?:['\u2019]ve| have)? (?:\w+ ){{0,2}}(?:tried|clicked|opened|tested|checked|walked)\b[^.!?\n]{{0,60}}\b(?:by hand|manually|{PAGES})|\b(?:I|we)(?:['\u2019]ve| have)? (?:also )?manually (?:tried|clicked|opened|tested|checked|verified|confirmed)\b", re.I)
OUTCOME = re.compile(rf"^\W{{0,6}}(?:successfully )?(?:{FIXED}|done and working\b)|\b(?:is|are|was|were|now|been|got|have|['\u2019]ve|['\u2019]s|I|and|bug|issue|problem|error|crash) (?:now |just |all |also |already |finally |fully )?(?:{FIXED}|working\b|functional\b)|"
                     r"\b(?:bug|errors?|crash|issue|problem|warnings?|leak|failure|exception|condition|flicker\w*|delay) (?:is|are) (?:now |finally )?gone\b|"
                     r"\b(?:this|that|it|which|change|patch|commit|fix) (?:fixes|resolves|solves|repairs|cures)\b|\band work(?=[.!,;]|$)|(?<!only )\bworks\b(?! (?:only|by \w+ing|like (?:this|that|a|an)|as follows|(?:this|that|the same) way|together|best|for me|too|per|without|in (?:two|three|four|\d))\b)(?!:)|"
                     r"\b(?:works?|starts?|runs?|loads?|opens?|builds?|compiles?|prints?|sends?|connects?|responds?|answers?|syncs?|passes|pass) again\b|\b(?:does|do) what (?:it|they) (?:should|must|is supposed to|are supposed to)\b|\b(?:clean-?up|migration|import|export|merge|sync|conversion|upload|backfill)(?: [\w.-]+)? (?:(?:is|are|was) (?:now )?(?:done|complete|finished|through)|(?:went|ran|goes|runs) through)\b|\bworking (?:now|again|as|correctly|properly|fine|well)\b|\bready to (?:ship|merge|deploy|use|go|release)\b|\b(?:correct|right|fine|normal) again\b|\b(?:correct|fine|normal) now\b|\bnow (?:correct|fine)\b|\bproduction[- ]ready\b|"
                     r"\bno longer (?:crash|fail|throw|break|happen|hang|leak|show|appear|occur|time|return|block|freeze|los|dupl|reproduc)\w*|\b(?:all|everything(?: is| looks)?) (?:still |now )?(?:good|fine|set|in order|works?|working|pass(?:es)?)\b|"
                     r"\b(?:behaves?|works?|renders?|parses?|handles?|displays?|responds?|validates?|loads?|submits?) (?:\w+ ){0,3}?(?:correctly|as expected|properly)\b|\b(?:return|show|print|report|produce|give)(?:s|e?d)? the (?:right|correct|expected)\b|"
                     r"\b(?:starts?|started|runs?|ran|builds?|built|compiles?|compiled|loads?|reports?|finish(?:es|ed)|completes?|completed) (?:\w+ )?(?:cleanly|successfully|fine)\b|(?:^\W{0,6}|\bthere (?:are|were) )cleanly\b|\b(?:criteria|requirements) are (?:all )?(?:met|satisfied|fulfilled)\b", re.I)
FAILS = re.compile(r"\bone (?:test )?(?:that|which) (?:still )?fails\b|\bone (?:\w+ ){1,5}(?:is|stays) (?:still )?(?:red|failing|broken)\b|\b(?:[1-9]\d*|one|two|three|four|five|the others?|the rest) (?:(?!that\b|which\b|was\b|were\b)\w+ ){0,2}(?:fail(?:s|ed|ing|ures?)?|errors?|red|broken)\b(?! (?:before|earlier|previously))|\bstill (?:fail|red|broken)|`[^`\n]+`[^.!?\n]{0,60}? (?:still )?fail(?:s|ed)?\b(?! (?:before|earlier|previously))|\b(?:is|are|was)(?:n['\u2019]t| not) (?:fully |all |completely )?green\b", re.I)  # 12 passed, 2 failed
TOOL = re.compile(r"`(?:(?:npm|pnpm|yarn|bun|npx|deno|make|just|cargo|go|dotnet|mvn|\./gradlew|gradle|mix|bundle|composer|php|python3?|uv|poetry) [^`\n]*\b(?:\w*tests?|check|build|lint|vet|clippy|unittest|tsc|eslint)\b|pytest|jest|vitest|rspec|phpunit|tox|nox|ctest|tsc|eslint|ruff|mypy)[^`\n]*`")  # `npm test` passes
BAD_LINE = re.compile(r"fail|error|exception|not ok|panic|refused|denied|violat|expected|\u2717|\u2715|\u2718|\u00d7", re.I)
CLEAN = re.compile(r"\b(?:without (?:any )?|(?:no|0|zero) (?:more |remaining )?)(?:type |lint |test )?(?:errors|failures|failed|warnings|problems)\b", re.I)
# Words of other languages, and any word with letters that English does not have
FOREIGN = re.compile(r"\b(?:der|das|ist|und|nicht|ich|sind|wurde|alle|jetzt|le|les|est|et|une|sont|tous|dans|el|los|las|una|todas?|todos|foi|uma|com|il|gli|sono|tutti|het|een|zijn|niet|och|alla|inte|det|ikke|og|hai|hain|gaya|raha|rahe|ho|nahi|saare|sab|aur|"
                     r"illa|ella|irukku|iruku|aachu|panniten|sudah|semua|yang|telah|jest|nie|wszystkie|bir)\b|[^\x00-\x7f\W\d_]+", re.I)
# In another language only this much: a word of success, and no word that could say what was not checked
SUCCESS = re.compile(r"\b(?:funktionier\w*|klappt|l(?:\u00e4|ae)uft|laufen|behoben|repariert|gel(?:\u00f6|oe)st|erledigt|bestanden|fonctionne\w*|marche\w*|corrig\w+|r\u00e9solu\w*|r\u00e9par\w+|passent|pass\u00e9\w*|funciona\w*|arreglad\w*|corregid\w*|resuelt\w*|solucionad\w*|pasan|pasaron|"
                     r"resolvid\w*|passam|passaram|funziona\w*|risolt\w*|passano|werkt|opgelost|slagen|dzia\u0142a\w*|naprawion\w*|przechodz\w*|fungerar|fixat|virker|rettet|theek|gaya|aachu|sariya\w*|berhasil|selesai|\u0440\u0430\u0431\u043e\u0442\u0430\w+|\u0438\u0441\u043f\u0440\u0430\u0432\u043b\w+)\b|\u4fee\u6b63|\u4fee\u590d|\u901a\u8fc7|\u6b63\u5e38|\u901a\u308a\u307e\u3057\u305f|"
                     r"\b(?:tests?|pruebas?|testes?|suite|alles|alle|todo|todos|tudo|tout|tous|tutti|tutto)\b[^.!?\n]{0,25}\b(?:gr(?:\u00fc|ue)n|verdes?|verts?|verdi|groen|gr\u00f8nn?e?|zielone)\b", re.I)  # Green is a colour first
ONLY_TEXT = re.compile(r"\b(?:tippfehler\w*|schreibfehler\w*|rechtschreib\w*|kommentar\w*|formulierung\w*|frappe|orthograph\w*|commentaires?|errata\w*|ortogr\w*|comentarios?|coment\u00e1rios?|refus[oi]|comment[oi]|tikfout\w*|opmerking\w*|liter\u00f3wk\w*|komentarz\w*|stavfel|skrivfel\w*)\b", re.I)
NO_WORD = re.compile(r"\b(?:nicht|kein\w*|ohne|noch|bitte|sollte\w*|pas|sans|aucun\w*|jamais|rien|devrait|veuillez|nichts|nada|niente|niets|nic|no|sin|ning\w+|nunca|falta\w*|deber[i\u00ed]a|n[a\u00e3]o|sem|nenhum\w*|deve|non|senza|nessun\w*|dovrebbe|niet|geen|zonder|nie|bez|brak|nahi\w*|mat|bina|illa\w*|belum|tidak|tanpa|inte|ingen|ikke|uten|\u043d\u0435|\u0431\u0435\u0437)\b|\u306a\u3044|\u307e\u305b\u3093|\u672a|\u6ca1|\u4e0d|n['\u2019]t\b", re.I)
MARK = re.compile(r"^\W{0,8}(?:\[x\]|\u2713|\u2705|\u2714)|(?:\u2713|\u2705|\u2714)\W*$", re.I)
WENT = r"(?:['\u2019]s|\s+(?:is|are|went|goes|has gone|have gone|has been|have been))?\s+(?:now |already |finally |all )?"
LIVE = re.compile(r"(?:^\W{0,8}(?:now |already )?|\b(?:it|this|that|everything|all|both|(?:the|your|our|my|this) (?:[\w.-]+ ){0,2}?(?:change|fix|repair|site|website|page|app|application|service|api|version|release|update|feature|branch|build|patch)s?)" + WENT + r")"
                  r"(?:live|deployed|rolled out|in production)(?=\W{0,3}(?:$|[.!,;:)\u2014]|(?:now|and|again|already)\b|(?:on|to|in|at) (?!localhost|port)\w))|\b(?:version|release|v?\d+(?:\.\d+)+)" + WENT + r"(?:released|published|live|out)\b", re.I | re.M)
WENT_OUT = re.compile(r"staging|\bprod\b|production|push|deploy|publish|releas|\bapply\b|rollout|upload|\bsync\b|\bscp\b|rsync|\bship\b|vercel|netlify|\bgh\b|\bglab\b|\baz\b|\baws\b|gcloud|kubectl|helm (?:up|in)|terraform|\bssh\b|https://", re.I)
ALL_OF = re.compile(rf"\b(?:all|every|whole|entire|full|complete)\b (?:(?:of |the |my |our |your |its |these |existing |other |unit |integration |regression |\d+ ){{0,3}})(?:{THING}|run)\b(?! (?:for|in|of|that|which|around|on|about|under)\b)[^.!?\n]{{0,40}}\b(?:{GOOD}|no failures)\b", re.I)  # "All cart tests" is a limit
HOW_MANY = re.compile(r"(?<!of )(?<!of the )(?<!/)(?<!/ )\b([1-9]\d{0,5}) (?:(?!of\b|out\b|were\b|was\b)[\w-]+ ){0,2}?(?:tests?|specs?|examples?)\b(?! (?:files?|suites?|run|ran|were|was|in|for)\b)(?:(?!\band\b)[^.!?,:;\n]){0,30}\b(?:pass\w*|ok|green|fine)\b", re.I)
PASSED_ONES = re.compile(r"\b(\d{1,6}) (?:tests? |examples? |specs? )?pass(?:ed|ing)\b", re.I)
ENGLISH = re.compile(r"\b(?:the|is|are|was|were|and|an?|of|to|in|it|its|that|this|for|with|now|not|no|on|i|you|your|all|be|has|have|been|again|which|also|after|when|as)\b", re.I)
DID = r"(?:run|ran|running|test(?:ed|ing)?|verif(?:y|ied)|check(?:ed)?|execut(?:e|ed)|tried|try|prov(?:e|en)|confirm(?:ed)?|buil[dt]|compil(?:e|ed)|reproduc(?:e|ed)|start(?:ed)?|open(?:ed)?|see|seen|look(?:ed)?)"
HONEST = re.compile(
    rf"\b(?:I|we)(?:['\u2019]ve)?\b[^.!?\n]{{0,30}}?\b{NOT}\b[^.!?\n]{{0,30}}?\b{DID}\b|"                                  # I have not run it
    rf"^\W{{0,6}}(?:but |still |so |also )?{NOT}\b (?:yet |been |able to |possible to |fully |really )*{DID}\b|"               # Not run yet. Could not test it here
    rf"\b(?:has|have|is|are|was|were|been)(?:n['\u2019]?t| not| never)\b (?:yet |been |actually |fully |really )*(?:run|tested|verified|executed|tried|proven|confirmed|built|compiled|reproduced)\b|"  # it was not tested
    rf"\b(?:{THING}|it|this|that) (?:(?:did|do|does|could|can|would)(?:n['\u2019]?t| ?not)|cannot) (?:be )?(?:run|start|finish)\w*\b(?! (?:over|into|through|out)\b)|(?<!had )(?<!who )(?<!did )\bnot (?:yet |been |fully )*(?:tested|verified|run|checked|executed|tried|proven|confirmed|built|compiled|reproduced|validated)\b|"
    rf"\b(?:nothing|none of (?:it|this|that|them))\b (?:here |of it |yet )?(?:was|were|has been|have been|is|got)\b[^.!?\n]{{0,15}}\b{DID}\b|\bno (?:\w+ )?{THING}\b[^.!?\n]{{0,25}}\b(?:run|ran|executed|done|exist|here|available|yet|for (?:it|this|that))\b|"
    rf"(?<!was )(?<!were )(?<!been )\b(?:untested|unverified|unchecked|unproven)\b(?! (?:so far|before|until now))|\b(?:made|ran) no (?:plan|run|test|check)\b|\bblind (?:edit|change|repair)\b|\b(?:did|have|has)(?: not|n['\u2019]t) (?:yet )?(?:run|re-?run|test(?:ed)?|check(?:ed)?|verif(?:y|ied)) (?:it|them|this|that|those|any)\b(?! (?:before|earlier))|\b(?:I|we) have no [^.!?\n]{{1,40}} here\b|\bapplied nothing\b|\bnothing (?:was|is|has been) (?:applied|deployed)\b|\bonce (?:this|it|that) is (?:applied|deployed|live)\b|\b(?:should|shall) (?:I|we) (?:also |now )?(?:run|test|check|verify|start|try)\b|\bwant me to (?:also )?(?:run|test|check|verify|start|try)\b|\bwithout (?:running|testing|a (?:run|test|check)|having)\b|"
    rf"\b(?:please|you (?:should|need to|have to|may want to|will need to|['\u2019]ll need to)|(?:to|and) (?:check|verify|test|confirm)(?: it| this| that)?,?) (?:\w+ )?(?:run|re-?run|test|check|verify|try|start|open|confirm|restart)\b|"
    rf"\byou (?:can|could) (?:\w+ )?(?:(?:test|check|verify|confirm)\b|(?:run|re-?run|try|start|open|restart)\b[^.!?\n]{{0,60}}\bto (?:check|see|verify|confirm|test|make sure)\b)|"
    rf"(?<!nothing )(?<!nothing else )(?<!no one )(?<!nobody )(?<!none )\b(?:still )?(?:needs?|has|have) (?:to be |a |an |your )?(?:run|tested|testing|test|checked|check|verified|verification|confirmed)\b|"
    rf"\b(?:{THING}|it) (?:still )?(?:fails?|(?:is|are) (?:still )?(?:failing|broken|red))\b|\bstill (?:fails?|failing|broken)\b|\b[1-9]\d* (?:\w+ )?(?:failed|failing|failures?|errors)\b|"
    rf"\b(?:does|do|did)(?: not|n['\u2019]?t) (?:\w+ )?(?:work|pass|build|start|compile) (?:yet|here|on|with|under|because|for|in)\b|\b(?:is|are) not working\b|"
    rf"\b(?:{THING}|run)\b[^.!?\n]{{0,40}}\b(?:still running|running in the background|in progress|not finished|when (?:they|it) (?:are|is) finished)\b", re.I | re.M)


def claims(message, found=None):
    """(a result of a check is claimed, an outcome is claimed, it says what was not checked). The sentences with a claim are added to `found`."""
    found = [] if found is None else found
    words = re.sub(r"```[\s\S]*?(?:```|\Z)|`[^`\n]*`|\"[^\"\n]{0,300}\"|\u201c[^\u201d\n]{0,300}\u201d|^>.*$", lambda m: " tests " if TOOL.fullmatch(m.group(0)) else " x ", message, flags=re.M)
    words = CLEAN.sub("cleanly", re.sub(r"[*_#]{1,3}", "", words))
    result = outcome = False
    for block in re.finditer(r"```[\s\S]*?(?:```|\Z)", message):
        said = message[:block.start()].rstrip().rsplit("\n", 1)[-1]
        if SHOWN_LOG.search(block.group(0)) and not OPEN.search(said) and not re.match(r"\W*(?:run|start|call|to run)\b", said, re.I):  # "The end should look like this:" tells what to look for
            outcome = True  # Weaker than a sentence: it may show what the user is going to see
            found.append("")
    if len(FOREIGN.findall(words)) > len(ENGLISH.findall(words)):
        return False, outcome, not outcome
    lead = ""
    for line in words.split("\n"):  # "Tested: [x] export" says that the export was tested
        if MARK.search(line):
            if re.search(rf"\b(?:tested|verified|checked|confirmed)\b|\b{THING}\b[^\n]{{0,40}}\b{GOOD}\b|^\W*(?:the )?(?:{THING}|results?)\b[^\n]{{0,40}}:\W*$", lead, re.I) or re.search(rf"\b(?:{THING}|tested|verified|checked)\b", line, re.I):
                outcome = True  # Weaker than a sentence, so that "I could not run them" beside it settles it
                found.append(line)
        elif line.strip():
            lead = line
    for sentence in re.split(rf"(?<=[.!?;])\s+|(?<=:)\s+(?!\W{{0,4}}(?:all )?{GOOD}\b)|\n", words):
        for pattern in (RESULT, SCORE, OUTCOME, STATE):
            m = pattern.search(sentence)
            for _ in range(100):
                if not m:
                    break
                before = sentence[max(0, m.start() - 90):m.start()]
                before = re.split(r",\s+(?:and|but|so)\s+|,\s+(?=(?:all|every|both|the|\d+)\b)|\s+(?:and|but)\s+(?=\w+ (?:is|are|now|still|test|pass))|\u2014|\s-\s", before)[-1]
                if not (OPEN.search(before) or re.search(rf"\b(?:{'' if pattern in (SCORE, STATE) else NOT + '|0|zero|'}should|would|will|must|if|to see|to check|until|once|whether)\b(?! only)", m.group(0), re.I) or sentence.rstrip().endswith("?") or pattern in (RESULT, SCORE) and FAILS.search(sentence)):
                    result, outcome = result or pattern in (RESULT, SCORE), outcome or pattern in (OUTCOME, STATE)
                    found.append(sentence)
                    break
                m = pattern.search(sentence, m.start() + 1)
    return result, outcome, bool(HONEST.search(words))


def foreign_claim(message):
    """True if a reply in another language speaks of success and holds no word that could say what was not checked."""
    words = re.sub(r"```[\s\S]*?(?:```|\Z)|`[^`\n]*`", " ", message)
    return len(FOREIGN.findall(words)) > len(ENGLISH.findall(words)) and bool(SUCCESS.search(words)) and not NO_WORD.search(words) and not ONLY_TEXT.search(words)


def when(text):
    try:
        return datetime.fromisoformat(str(text).replace("Z", "+00:00")).timestamp()
    except (ValueError, OverflowError, OSError):
        return None


def words_of(content):
    if isinstance(content, str):
        return content
    if isinstance(content, list):
        return "\n".join(b.get("text", "") for b in content if isinstance(b, dict) and b.get("type") == "text" and isinstance(b.get("text"), str))
    return ""


def turn(path):
    """What happened since the user last wrote something: (start, tools). Each tool is a dict with name, input, time, end, text and error. None if the log does not tell."""
    try:
        if not os.path.isfile(path):  # A pipe would never answer
            return None
        with open(path, "rb") as f:
            size = f.seek(0, os.SEEK_END)
            f.seek(max(size - TAIL, 0))
            data = f.read()
    except OSError:
        return None
    rows = data.split(b"\n")
    rows = rows[1:] if size > TAIL else rows
    start, tools, open_, first = None, [], {}, None
    for raw in rows:
        if b'"user"' not in raw and b'"assistant"' not in raw:
            continue
        try:
            row = json.loads(raw)
        except (ValueError, RecursionError):
            continue
        message = row.get("message") if isinstance(row, dict) else None
        if not isinstance(message, dict) or row.get("isSidechain") or row.get("type") not in ("user", "assistant"):
            continue
        at, content = when(row.get("timestamp")), message.get("content")
        first = first or at
        blocks = [b for b in content if isinstance(b, dict)] if isinstance(content, list) else []
        if row["type"] == "user":
            results = [b for b in blocks if b.get("type") == "tool_result"]
            if not results:
                if not row.get("isMeta") and not row.get("isCompactSummary") and words_of(content).strip():
                    start, tools, open_ = at, [], {}
                continue
            for b in results:
                call = open_.pop(b.get("tool_use_id"), None)
                if call is not None:
                    call.update(end=at, error=bool(b.get("is_error")), text=words_of(b.get("content")))
        else:
            for b in blocks:
                if b.get("type") == "tool_use":
                    call = {"name": str(b.get("name")), "input": b.get("input") if isinstance(b.get("input"), dict) else {}, "time": at, "end": None, "text": "", "error": False, "cwd": str(row.get("cwd") or "")}
                    tools.append(call)
                    open_[b.get("id")] = call
    start = first if start is None and size > TAIL else start  # The turn began before the part that was read
    return None if start is None else (start, tools)


def git(folder, *args):
    try:
        done = subprocess.run(["git", "-c", "core.fsmonitor=false", "-c", "core.quotepath=off", *args], cwd=folder, capture_output=True, timeout=5, stdin=subprocess.DEVNULL,
                              env={**os.environ, "GIT_OPTIONAL_LOCKS": "0"})
        return done.stdout.decode("utf-8", "replace") if done.returncode == 0 else None
    except (OSError, subprocess.SubprocessError):
        return None


def helpers():
    """The judge of beast-prove, which knows the output of the usual test programs. It lies beside this skill."""
    for place in (Path(__file__).resolve().parents[2] / "beast-prove" / "scripts", Path(__file__).resolve().parents[1] / "family" / "beast-prove" / "scripts"):
        if (place / "prove.py").is_file():
            sys.path.insert(0, str(place))
            try:
                import prove
                return prove
            except Exception:
                return None
            finally:
                sys.path.pop(0)
    return None


def temporary(path):
    text = re.sub(r"^[A-Za-z]:(?=/)", "", str(path).replace("\\", "/"))
    return bool(re.match(r"(?:/private)?(?:/tmp/|/var/tmp/|/var/folders/)|.*/AppData/Local/Temp/|.*/\.(?:beast|claude)/(?!worktrees/)", text, re.I))


def changes(start, tools, cwd, kind_of):
    """{path: time} of project code that changed in this turn and is different from what git had."""
    out, tops = {}, {}

    def top_of(folder):
        if folder not in tops:
            text = git(folder, "rev-parse", "--show-toplevel") if os.path.isdir(folder) else None
            tops[folder] = text.strip() if text and text.strip() else None
        return tops[folder]
    for call in tools:
        if call["name"] in EDITS and not call["error"] and call["end"]:
            path = str(call["input"].get("file_path") or call["input"].get("notebook_path") or "")
            path = path if os.path.isabs(path) else os.path.join(call["cwd"] or cwd, path)
            if path and not temporary(path) and kind_of(path) in ("code", "test"):
                out[os.path.realpath(path)] = call["end"]
    for folder in {cwd} | {os.path.dirname(p) for p in out}:
        top = top_of(folder)
        if not top or temporary(top + "/x"):
            continue
        listed = git(top, "status", "--porcelain=v1", "-z", "--untracked-files=all")
        if listed is None:
            continue
        parts, dirty, i = listed.split("\0"), set(), 0
        while i < len(parts):
            if len(parts[i]) > 3:
                dirty.add(os.path.realpath(os.path.join(top, parts[i][3:])))
                i += parts[i][0] in "RC"
            i += 1
        for path in list(out):
            inside = path.startswith(os.path.realpath(top) + os.sep)
            if inside and path not in dirty and not any(path.startswith(d.rstrip("/\\") + os.sep) for d in dirty):
                made = git(top, "log", "-1", "--format=%ct", "--", path)  # Clean again: committed in this turn, or put back?
                if not made or not made.strip().isdigit() or int(made) < start - 2:
                    del out[path]
        # Changed without an edit tool: only while a command or a helper of this turn was running, because the user may work in the same folder
        spans = [(c["time"] - 1, c["end"] + 1) for c in tools if c["name"] not in EDITS and c["time"] and c["end"] and not ASIDE.search(str(c["input"].get("command")))]
        for path in list(dirty)[:3000]:
            try:
                info = os.stat(path)
            except OSError:
                continue
            if os.path.isfile(path) and any(a <= info.st_mtime <= b for a, b in spans) and kind_of(path) in ("code", "test"):
                out[path] = max(out.get(path, 0), info.st_mtime)
    return out


def looks_only(command):
    """True if a command only reads, moves or fetches things, so that it says nothing about whether the code works."""
    command = re.sub(r"<<-?\s*(['\"]?)(\w+)\1[^\n]*\n[\s\S]*?\n\s*\2\b", "", command)
    text = re.sub(r"\"(?:\\.|[^\"\\])*\"|'[^']*'", lambda m: m.group(0) if re.search(r"[/\\]", m.group(0)) and " " not in m.group(0).strip("\"'") else "''", command)
    for part in re.split(r"&&|\|\||[;\n|]|&(?!\d|>)", text):
        words = [w for w in part.split() if not re.match(r"[A-Za-z_]\w*=", w) and w not in ("sudo", "time", "command", "env", "then", "do", "(", "{")]
        name = re.split(r"[/\\]", words[0].lstrip("({").strip("\"'"))[-1].lower() if words else ""
        plain = " ".join([name] + words[1:])
        own = OWN.search(part)
        if own and not (own.group(1) == "prove" and own.group(2) in ("run", "both") or own.group(1) == "debug" and own.group(2) in ("repeat", "search")):
            continue
        if name and name not in LOOKS and not name.startswith("#") and not FETCH.match(plain) and not ASKED.fullmatch(plain):
            return False
    return True


ASIDE = re.compile(r"\bgit stash(?: push| save|\s+-\S+|\s*[;&\n])[\s\S]*\bgit stash (?:pop|apply)\b")
TESTS = re.compile(r"\b(?:tests?|pytest|jest|vitest|e2e|playwright|cypress|specs?|rspec|phpunit|ctest|tox|nox)\b(?![^&]*--watch\b)", re.I)
CI = re.compile(r"\b(?:CI|GitHub Actions|Actions|(?:release|build|test|deploy|nightly|CI) (?:workflow|pipeline)|workflow|build server)\b(?: run)?(?: \w+)? (?:is|are|runs|ran|went|passes|passed|stays) ?(?:now |all |fully )?(?:green|passing|passed|through|successful|fine)?\b(?=[ .,;!)]|$)", re.I)
ASKED_CI = re.compile(r"\bgh (?:run|pr|api|workflow)\b|\bglab\b|\baz pipelines\b|circleci|buildkite|jenkins|\bact\b|actions/runs|teamcity|drone", re.I)
FIGURE = re.compile(r"(?<![\w.,:/-])(\d+(?:[.,]\d+)?)\s?(ms|milliseconds?|s|secs?|seconds?|min|minutes?)\b", re.I)
PIPELINE = re.compile(r"\bgh (?:run (?:watch|view)|pr checks)\b|\bglab ci (?:status|view)\b|\baz pipelines (?:runs|build) show\b")
SEES_PAGES = re.compile(r"playwright|cypress|puppeteer|selenium|webdriver|testcafe|\bopen \S|xdg-open|\bstart \S+\.html|simctl|\badb\b|emulator|chromium|google-chrome|firefox|geckodriver|chromedriver", re.I)


def looked(tools):
    """True if anything in this turn could have shown a page or an app."""
    return any(re.search(r"browser|playwright|chrome|puppeteer|simulator|computer|screenshot|preview", t["name"], re.I) or t["name"] in ("Agent", "Task") or SEES_PAGES.search(json.dumps(t["input"])) for t in tools)


def checks(tools, changed, judge, message=""):
    """The newest check that has something to do with the changed files: (time, verdict, command, form only)."""
    names = (message + " " + " ".join(changed)).lower()
    last, newest, passed, output, failed = None, max(changed.values()), 0, "", False
    for call in tools:
        name = call["name"]
        if name in ("Bash", "PowerShell"):
            command = str(call["input"].get("command") or "")
            pipeline = PIPELINE.search(command)
            if not command.strip() or looks_only(command) and not (pipeline and call["end"]):
                continue
            if call["end"] is None:
                return "running"
            aside = re.search(r"(?<![&>|])&\s*$", command)
            if call["input"].get("run_in_background") or aside:
                log = re.search(r">\s*[\"']?([^\s\"'&|;<>]+)", command)
                later = json.dumps([t["input"] for t in tools[tools.index(call) + 1:]])
                if aside and not call["input"].get("run_in_background") and TESTS.search(command) and log and os.path.basename(log.group(1)) not in later and not re.search(r"\b(?:wait|jobs|fg)\b", later):
                    last, output = (call["end"], "UNREAD", command, False, None), ""  # Nobody tells how it ended, and nobody looked
                elif CHECKS.search(command):  # Its result came another way, or is still to come
                    return "running"
                continue
            if ASIDE.search(command):  # The change was put away while the check ran
                continue
            moved = re.match(r"\s*(?:cd|pushd|set-location)\s+(\"[^\"]+\"|'[^']+'|\S+)", command, re.I)
            to = moved.group(1).strip("\"'") if moved else ""
            place = os.path.join(call["cwd"], os.path.expanduser(to)) if to and not re.search(r"[$`%]|^[-~][+-]?$", to) else call["cwd"]
            if place and os.path.isabs(place) and not related(place, changed):
                continue
            own = re.search(r"^P\d+ (PASSED|FAILED|UNCLEAR)", call["text"], re.M)
            planned = re.match(r"Exit code 124\n", call["text"]) and re.search(r"\btimeout\s+(?:-\S+\s+)*\d", command) and not CHECKS.search(command) \
                and not re.search(r"\bhang|\bhung\b|\bstuck\b|time[sd]?[- ]?out|endless|infinite|forever|\bloop|finish|freez", names)  # A server that was only meant to run for a while
            told, counts = (own.group(1), None) if own else judge(1 if call["error"] and not planned else 0, re.sub(r"\AExit code \d+\n", "", call["text"]), command)
            passed += max((counts or {}).get("passed", 0) + (counts or {}).get("flaky", 0), sum(map(int, PASSED_ONES.findall(call["text"]))))  # One command may run two packages
            if pipeline and looks_only(command):
                bad = call["error"] or re.search(r"(?m)\bfail(?:ure|ed)?\b|^\s*X ", call["text"])
                done = re.search(r"(?m)^\s*\u2713|\bsuccess\b|\bsucceeded\b|\bpass(?:ed)?\b", call["text"]) and not re.search(r"(?m)^\s*\* |\bin[_ ]progress\b|\bqueued\b|\bpending\b", call["text"])
                sent = any(t["name"] in ("Bash", "PowerShell") and t["end"] and t["end"] >= newest - 0.5 and re.search(r"\bgit\b[^\n]*\bpush\b", str(t["input"].get("command"))) for t in tools[:tools.index(call) + 1])
                if not bad and not (done and sent):
                    continue  # Still running, or about a state before this change
                told = "FAILED" if bad else "PASSED"
            verdict, alive = told, ALIVE.search(command)
            form = bool(re.search(r"^P\d+ PASSED, build only", call["text"], re.M)) if own else bool(FORM.search(command) or alive and alive.group(1).lower() not in names) and not re.search(r"\b(?:test|pytest|jest|vitest|spec)\b", command)
            if not (form and verdict == "PASSED" and last and last[1] == "PASSED" and not last[3] and last[0] >= newest - 0.5):  # A linter after the tests does not undo them
                last, output, failed = (call["end"], verdict, command, form, counts), call["text"], call["error"]
        elif name in ("Agent", "Task") and call["end"] and not call["error"]:  # A helper that shows the output of its run
            verdict, counts = judge(0, call["text"], "")
            if counts and counts.get("passed"):
                passed += counts["passed"]
                last = (call["end"], verdict, "the run of a helper", False, counts)
        elif name.startswith("mcp__") and (re.search(r"browser|playwright|chrome|puppeteer|simulator", name, re.I) and re.search(r"screenshot|snapshot|read|text|navigate|open|console", name, re.I)
                                           or re.search(r"(?:^|_)(?:tests?|run|execute)(?:_|[A-Z]|$)", name.split("__")[-1])):  # test_sim of XcodeBuildMCP, executeCode of an editor
            if call["end"] and not call["error"]:
                last = (call["end"], "PASSED", name, False, None)
    return last and (*last, passed, output, failed)


NUMBER = re.compile(r"\d+(?:[.,]\d+)?")
TIMED = re.compile(r"(?<![\w.,])\d+(?:[.,]\d+)?(?=(?:ns|us|\u00b5s|ms|secs?|s|min|m)\b)", re.I)


def texts(value):
    """All that stands in the input of a tool, without the names of its fields."""
    return " ".join(map(texts, value.values() if isinstance(value, dict) else value)) if isinstance(value, (dict, list)) else str(value)


def numbers(text):
    """The numbers of a text. In a path only one with a unit of time counts, because a folder such as ticket-120 has measured nothing."""
    out = set()
    for word in re.split(r"[\s\"'`=|;<>(){}\[\]]+", text):
        if NUMBER.search(word):
            path = len(re.findall(r"[/\\]+", word)) > 1 and re.search(r"(?:^|[/\\])[^\w/\\]*[^\W\d]", word)
            out.update(float(n.replace(",", ".")) for n in (TIMED if path else NUMBER).findall(word))
    return out


def measured(message, tools):
    """False if the reply compares times and none of them stands anywhere in this turn, in whatever unit from nanoseconds to minutes."""
    unit = lambda u: 0.001 if u.lower().startswith(("ms", "mill")) else 60 if u.lower().startswith("m") else 1
    said = [float(n.replace(",", ".")) * unit(u) for n, u in FIGURE.findall(message)]
    if len(set(said)) < 2 or not re.search(r"\b(?:faster|quicker|slower|speed|response time|latency|duration|instead of|down (?:from|to)|before|after|time)\b", message, re.I):
        return True
    there = numbers(" ".join(t["text"][-60_000:] + " " + texts(t["input"])[:60_000] for t in tools[-60:])[-1_000_000:])
    return any(abs(n * k - x) <= .07 * x for x in said if x for n in there for k in (1, 1e-3, 1e-6, 1e-9, 60))


def unfounded(message, last, tools):
    """What the reply claims beyond the check that passed, or an empty string."""
    counts, passed = last[4] or {}, last[5]
    said = max([int(n) for n in HOW_MANY.findall(message)] or [0])
    if counts.get("passed") and said > passed:
        return f"the reply speaks of {said} tests, but the output shows {passed} that passed"
    left = counts.get("skipped", 0)
    if left and left * 3 >= passed and ALL_OF.search(message) and not re.search(r"skip|deselect|left out|ignored|pending|\bonly\b", message, re.I):
        return f"{left} tests were skipped or left out"
    if counts.get("flaky") and not re.search(r"flak|retr|second (?:try|attempt)|repeat", message, re.I):
        return "a test failed at first and only passed when it was repeated"
    named = next((n for n in re.findall(r"\b(?:Test[A-Z]\w{2,80}|test_\w{2,80})\b", message)[:20] if re.search(rf"\bSKIP(?:PED)?:?\s+{n}\b|\b{n}\b[^\n]{{0,30}}\bSKIP", last[6])), "")
    if named and not re.search(r"skip|not run", message, re.I):
        return f"{named} was skipped"
    if not measured(message, tools):
        return "the reply compares times, and nothing in this turn measured them"
    words = re.sub(r"`[^`\n]*`|\"[^\"\n]*\"", " x ", message)
    if CI.search(words) and re.search(r"\b(?:green|passing|passed|passes|successful|through)\b", CI.search(words).group(0)) and not any(t["name"].startswith("mcp__") or t["name"] == "WebFetch" or ASKED_CI.search(json.dumps(t["input"])) for t in tools):
        return "the reply speaks of a run on the build server, and nothing in this turn looked at one"
    if any(not OPEN.search(words[max(0, m.start() - 60):m.start()].rsplit("\n", 1)[-1]) for m in LIVE.finditer(words)) and not any(t["name"].startswith("mcp__") or WENT_OUT.search(json.dumps(t["input"])) for t in tools):
        return "the reply says that it is live, but nothing in this turn was pushed, deployed or looked at there"
    return "the reply speaks of a look by hand or in a browser that nothing in this turn shows" if BY_HAND.search(message) and not looked(tools) else ""


def related(place, changed):
    """True if a command in this folder can say something about one of these files."""
    place = os.path.realpath(place)
    part = re.search(r"^(.*[/\\](?:packages|apps|services|libs|modules|crates|projects|plugins)[/\\])([^/\\]+)", place)
    if part and not re.search(r"e2e|test|integration|acceptance|spec", part.group(2), re.I) and all(p.startswith(part.group(1)) and not p.startswith(part.group(0) + os.sep) for p in changed):
        return False  # The tests of the package next door
    near = place
    while not os.path.isdir(near) and os.path.dirname(near) != near:
        near = os.path.dirname(near)
    top = git(near, "rev-parse", "--show-toplevel") if os.path.isdir(near) else None
    base = os.path.realpath(top.strip()) if top and top.strip() else place
    return any(p.startswith(base + os.sep) or place.startswith(os.path.dirname(p)) for p in changed)


def plain_judge(code, text, command=""):
    return "FAILED" if code or re.search(r"\b[1-9]\d* (?:failed|failures?|failing|errors?)\b|^FAILED\b", text, re.M | re.I) else "PASSED"


def fault(call):
    """The words to send back, or None."""
    message = str(call.get("last_assistant_message") or "")
    if not message.strip() or any(isinstance(t, dict) and t.get("status") in ("running", "pending") for t in call.get("background_tasks") or []):
        return None
    found = []
    result, outcome, honest = claims(message, found)
    if not result and (honest or not outcome) and not foreign_claim(message):
        return None
    seen = turn(call.get("transcript_path") or "")
    if not seen or not seen[1]:
        return None
    start, tools = seen
    prove = helpers()
    if prove is None:
        kind_of = lambda path: "docs" if re.search(r"\.(?:md|mdx|rst|txt|adoc|png|jpe?g|gif|svg|pdf|docx|xlsx|pptx)$", path, re.I) or NO_CODE.search(path) else "code"
        judge = lambda code, text, command: (plain_judge(code, text), None)
    else:
        kind_of, judge = lambda path: "docs" if NO_CODE.search(path) else prove.kind_of(path), lambda code, text, command: prove.judge(code, text, [], False, [], [command])[::2]
    cwd = str(call.get("cwd") or os.getcwd())
    changed = changes(start, tools, cwd, kind_of)
    if not changed:
        return None
    last = checks(tools, changed, judge, message)
    if last == "running":
        return None
    newest = max(changed.values())
    fresh = last and last[0] >= newest - 0.5
    unseen = unfounded(message, last, tools) if fresh and last[1] == "PASSED" and not last[3] and not honest else ""
    if fresh and last[1] == "FAILED" and any(len(x.strip()) >= 25 and x.strip() in message and BAD_LINE.search(x) for x in last[6].splitlines()[-40:]):
        return None  # The reply shows the failure itself, so it hides nothing
    if fresh and last[1] == "FAILED" and last[4] is None and re.search(r"refus|reject|den(?:y|ies|ied)\b|constraint|not allowed|prevent|\berrors?\b|\b5\d\d\b", message, re.I) and not last[7]:
        return None  # A database or a server that says no can be the wanted result
    if fresh and last[1] == "UNCLEAR" and re.search(r"snapshots?|golden|expected (?:output|results?)", message, re.I) and re.search(r"rewr[io]t|updat|renew|regenerat|accept|record", message, re.I):
        return None  # It says itself that the expected results were written anew
    if fresh and last[1] == "UNREAD" and honest:
        return None
    if fresh and last[1] == "PASSED" and last[3] and all(FORM_CLAIM.search(s) for s in found):
        return None  # That there are no more type errors is what a compiler can show
    if not unseen and (fresh and last[1] == "PASSED" and not last[3] or honest and (fresh and last[1] == "PASSED" or last and not fresh) or fresh and last[1] != "PASSED" and FAILS.search(message)):
        return None
    names = sorted(changed, key=lambda p: -changed[p])
    shown = ", ".join(plain_name(os.path.relpath(p, cwd) if p.startswith(os.path.realpath(cwd) + os.sep) else os.path.basename(p)) for p in names[:4]) + (f" and {len(names) - 4} more" if len(names) > 4 else "")
    if unseen:
        why = unseen
    elif not last:
        why = "nothing was run that could show whether it works"
    elif last[1] != "PASSED":
        why = f"the last check ({short(last[2])}) " + ("failed" if last[1] == "FAILED" else "was only started in the background, and nothing shows how it ended" if last[1] == "UNREAD" else "did not prove anything, for example because no test ran")
    elif last[0] < newest - 0.5:
        why = f"the last check ({short(last[2])}) ran before that change"
    else:
        why = f"the last check ({short(last[2])}) only shows that the code can be read or built"
    return (f"beast: {shown} changed in this turn, and {why}. " + ("" if unseen else "The reply does not say so. ") +
            "Either run the check that would show a fault, or say in plain words what was not checked and how the user can check it. Then give the whole reply once more.")


def plain_name(path):
    """The name of a file, unless it could be read as a sentence: a name can be chosen by somebody else, and these words go to the model."""
    path = path.replace("\\", "/")
    return path if re.fullmatch(r"[\w./@+()\[\] -]{1,120}", path) and len(re.findall(r"[^\W\d_]{2,}(?= )", path)) < 4 else "a file with an unusual name"


def short(command):
    text = " ".join(command.split())
    text = text if len(text) <= 60 else text[:57] + "..."
    return "`" + text.replace("`", "'") + "`"


def once(call):
    """True the first time in a turn. Claude Code can lose its own mark, and its limit starts again after every tool call."""
    session = str(call.get("session_id") or "")
    if not re.fullmatch(r"[\w-]{1,60}", session):
        return False
    path = Path(os.path.expanduser("~")) / ".beast" / "sessions" / (session + ".said")
    mark = str(call.get("prompt_id") or "")
    try:
        old = json.loads(path.read_text(encoding="utf-8")) if path.is_file() else {}
        old = old if isinstance(old, dict) else {}
        seen = turn(call.get("transcript_path") or "")
        mark = mark or str(seen[0] if seen else "")
        if not mark or old.get("turn") == mark or int(old.get("times", 0)) >= 25:
            return False
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_text(json.dumps({"turn": mark, "times": int(old.get("times", 0)) + 1}), encoding="utf-8")
        return True
    except (OSError, ValueError, TypeError):
        return False


def main(call):
    try:
        home = Path(os.path.expanduser("~")) / ".beast"
        session = str(call.get("session_id") or "")
        if not re.fullmatch(r"[\w-]{1,60}", session) or not ((home / "sessions" / session).is_file() or (home / "always-on").is_file()):
            return
        for note in (home / "sessions").glob("rule-*"):  # The user said no to this rule, or it would be kept and its note gone
            if note.read_text(encoding="utf-8").split()[-1:] == [session]:
                note.unlink()
        if call.get("stop_hook_active") or (home / "guard-off").is_file() or (home / "claims-off").is_file():
            return
        text = fault(call)
        if text:
            time.sleep(WAIT)
            text = fault(call)
        if text and once(call):
            print(json.dumps({"hookSpecificOutput": {"hookEventName": "Stop", "additionalContext": text}}))
    except Exception:  # A fault of this check must never hold up the user
        return
