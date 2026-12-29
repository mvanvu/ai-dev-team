"""COST-36: text that reserves the machine, or holds heavy work until the machine is free or another session has
measured.

`holds` reads a text sentence by sentence. A hold is said in one phrase (`_ENGLISH`, `_VIETNAMESE`: wait for a free
machine, keep it quiet), or in two parts within a sentence or two neighbours: the machine is busy or somebody else
measures (`_TAKEN`), and work is held (`_HELD`). What passes: a hold that is negated, over or refused, one that names
the gate of run-heavy.sh or the user's order, a conflict over one database or stack, and wording that is only quoted
or explained.
"""

from unicodedata import normalize

from .rt import Re

# a machine of the product (a state machine, a card machine) is not the one the work runs on
_MACHINE = (
    r"(?<!state )(?<!vending )(?<!virtual )(?<!washing )(?<!coffee )(?<!card )(?<!payment )(?<!target )"
    r"(?:machine|computer|workstation|laptop|cpu|pc|host(?! \w+ available))"
    r"(?!-|'s|\s+(?:learning|code|id|name|type|image|layout|file)\b)\b")
# "free of old containers" says nothing of its load
_FREE = (
    r"(?:quiet|idle|free(?! of\b(?! (?:any |all |other )*(?:work|load|jobs|runs|tests)\b))|silent|calm|clear|unloaded"
    r"|released|yours|mine|not busy|no longer busy)")
_QUIET = r"(?:quiet|silent|undisturbed)"
_ADVERB = (
    r"(?:(?:as|all|so|very|really|totally|completely|entirely|absolutely|fully|mostly|otherwise|reasonably|now|still"
    r"|again|just|finally|truly|perfectly|kept|left) )?")
_HEAVY = (
    r"(?:tests?|builds?|lint\w*|heavy|suites?|runs?|jobs?|measur\w*|benchmark\w*|commands?|work|agents?|compil\w*"
    r"|sweeps?|e2e)")
# work that loads the machine, without the words any text has
_LOAD = (
    r"(?:tests?|test (?:runs?|suites?)|suites?|(?:image )?builds?|lint\w*|docker(?! \w)|heavy|compil(?:e|es|ing|ation)"
    r"|benchmarks?|e2e|tsc|phpstan)")
_WAIT = (
    r"(?:wait|waits|waiting|hold|holds|holding|held|pause|pauses|paused|postpone\w*|defer|defers|deferred|delay|delays"
    r"|delayed|queue behind)")
_LINK = r"(?:until|till|once|when|whenever|after|as soon as|before|while|whether|unless|if|as long as)"
# a product measures too: the width of a column, the size of an image
_NO_LAYOUT = (
    r"(?! (?:[^\s,;:.]+ ){0,3}?(?:sizes?|widths?|heights?|layouts?|images?|columns?|fonts?|distances?|pages?(?! load)"
    r"|sheets?|coverage|script)\b)")
_MEASURE = rf"(?:measur(?:ing|ements?|es?|ed)|benchmark(?:ing|s)?|timing(?: runs?)?|profiling|perf runs?)\b{_NO_LAYOUT}"
_OTHER = (
    r"(?:(?:the |an)?other|another|that|the second|your|their|neighbou?ring|peer) "
    r"(?:sessions?|leaders?|run|project|team|repo|repository)(?:'?s'?)?")
_ENDED = (
    r"(?: (?:is|are|has|have) (?:been )?(?:over|done|finished|ended|complete|completed)| (?:ends|stops|finishes))")
_FEW = r"(?:[^\s,;:]+ ){0,6}?"
_GETS = r"(?:is |gets |becomes |goes |has been |stays )"
_STARTS = r"(?:start|run|launch|begin|resume)"
_CLOCK = r"(?:about |around )?\d\d?[:h]\d\d"

# Each pattern has the words it is judged by in the group `hit`.
_ENGLISH = tuple(Re(pattern) for pattern in (
    # a hold until the machine is free; before the quiet-machine nouns, so that the wait is what a negation is read for
    rf"(?P<hit>\b(?:{_WAIT}|until|till) (?:[^\s;]+ ){{0,14}}?{_MACHINE} "
    rf"(?:is |are |gets |becomes |goes |to be |to become |has been |being )?(?:[a-z]+ )?{_FREE})\b",
    # "when the machine is free" holds only the work the sentence starts then
    rf"(?P<hit>\b{_LINK} (?:[^\s,;]+ ){{0,8}}?{_MACHINE} {_GETS}{_ADVERB}{_FREE})\b(?! or not\b)"
    rf"(?=[^;]*\b(?:{_LOAD}|measur\w*|jobs|start)\b)",
    rf"(?P<hit>\b(?:{_LOAD}|measur\w*|jobs|start)\b[^;]{{0,90}}? {_LINK} (?:[^\s,;]+ ){{0,8}}?{_MACHINE} "
    rf"{_GETS}{_ADVERB}{_FREE})\b(?! or not\b)",
    rf"(?P<hit>\b(?:tell|ping|notify|message|let|inform|write|report)(?: to)? (?:me|us|you)\b[^;]*? "
    rf"{_LINK} (?:[^\s,;]+ ){{0,8}}?{_MACHINE} {_GETS}{_ADVERB}{_FREE})\b",
    r"(?P<hit>\btime for (?:the )?(?:machine is free|free machine))\b",
    r"(?P<hit>\b(?:send|write|give) (?:me |us |you |your |my |the |a )+'?machine is (?:free|quiet|idle|yours))\b",
    rf"(?P<hit>\b(?:make sure|ensure|check|verify|see) (?:that |if |whether )?(?:the |this |your )?{_MACHINE} is "
    rf"{_ADVERB}{_FREE})\b(?=[^;]*\b(?:before|then|first|when|while)\b[^;]*\b(?:{_LOAD}|measur\w*)\b)",
    rf"(?P<hit>\b{_WAIT} (?:[^\s,;:]+ ){{0,6}}?(?:free|idle|quiet|unloaded) {_MACHINE})",
    rf"(?P<hit>\b(?:{_WAIT}|until|till)\b[^;]{{0,60}}?\b(?:the )?(?:machine |system |cpu )?load "
    r"(?:drops|falls|goes down|is low|is gone|is lower))\b",
    rf"(?P<hit>\b{_HEAVY} waits? for the machine)(?=\W*$|[,.)]| and\b)",
    rf"(?P<hit>\b(?:no|without|without any) other (?:load|work) on (?:the |this ){_MACHINE})",
    rf"(?P<hit>\b{_QUIET} {_MACHINE})",
    rf"(?P<hit>\b(?:need|needs|needed|require|requires|want|wants|have|has|keep|keeps|get|gets|give"
    rf"|gives|expect|expects|assume|assumes) (?:an? |the |its |your |my |our )?(?:(?!no |not )[a-z]+ )?"
    rf"(?:idle|unloaded|free|empty|dedicated) {_MACHINE})",
    rf"(?P<hit>\b(?:run|runs|test|time|measure|measuring|benchmark) (?:[^\s;:(),]+ ){{0,6}}?on "
    rf"(?:an? |the )?(?:idle|unloaded|free|empty|dedicated) {_MACHINE})",
    r"(?P<hit>\bquiet (?:period|stretch|window|slot|spell))\b",
    r"(?P<hit>\b(?:(?:i|we) (?:still |also |now )?(?:need|want|declare|reserve)|give me|declares?) "
    r"(?:[^\s,;:]+ ){0,3}?quiet (?:time|moment|phase|minutes|hours?|interval|\d+ minutes))\b",
    # quiet hours without held work are a setting of the product
    rf"(?P<hit>\b(?:during|in|wait for|until|after) "
    rf"(?:[^\s,;:]+ ){{0,3}}?quiet (?:time|phase|minutes|hours?|interval))\b"
    rf"(?=[^;]*\b{_LOAD}\b)",
    rf"(?P<hit>\b(?:keep|keeps|keeping|leave|leaves|leaving|need|needs|needing|want|wants|require|requires) "
    rf"(?:[^\s,;:]+ ){{0,2}}?{_MACHINE} (?:to be )?{_ADVERB}"
    rf"(?:{_FREE}|alone|to (?:me|us|itself|yourself|myself)|for(?= (?:the|my|our|me|us|this|that|a|\d))))\b",
    rf"(?P<hit>\b{_MACHINE}\b[^;]*? (?:need|needs|keep|keeps|leave|want|wants) it (?:to be )?{_ADVERB}"
    r"(?:quiet|idle|free|silent|undisturbed|alone))\b",
    rf"(?P<hit>\b{_MACHINE} (?:must|should|has to|have to|needs to|need to|is to|shall|will have to) "
    rf"(?:be|stay|remain|keep) {_ADVERB}(?:{_FREE}|undisturbed))\b",
    rf"(?P<hit>\b(?:reserve|reserves|reserved|reserving|book|books|claim|claims) (?:this |the |our |whole "
    rf"|entire )*{_MACHINE})",
    r"(?P<hit>\bblock (?:this |the |our |whole |entire )+machine for)\b",
    rf"(?P<hit>\b{_MACHINE} (?:is|stays|remains) (?:reserved|booked|taken|claimed|blocked|mine|ours))\b",
    rf"(?P<hit>\b(?:the |this |whole |entire )*{_MACHINE} (?:all )?to (?:itself|yourself|yourselves|myself|ourselves|me"
    r"|us|them))\b",
    rf"(?P<hit>\b(?:exclusive|sole) (?:use|access|hold)(?: of| to| on) (?:the |this )?{_MACHINE})",
    rf"(?P<hit>\balone on (?:the |this ){_MACHINE})",
    r"(?P<hit>\b(?:nothing|no one|nobody|no other (?:[a-z]+ ){0,2}?(?:process|session|agent|tests?|builds?|runs?|work"
    r"|jobs?|commands?|leader)(?:es|s)?)(?: else)?(?: heavy)? (?:may |must |should |can |will |is allowed to |is to "
    r"|shall )?(?:run|runs|start|starts|be running|be started|execute|executes))\b"
    rf"(?=[^;]*\b(?:{_MACHINE}|{_MEASURE}|meanwhile|in the meantime|during that time)(?!\w))",
    r"(?P<hit>\bnothing else (?:runs|may run|must run|should run|will run)(?: now| then)?)\s*(?:$|[,)-])",
    rf"(?P<hit>\b(?:make sure|ensure|check|while|when|only if|until|as long as) (?:that )?(?:nothing else|no "
    rf"other (?:[a-z]+ )?{_HEAVY}|no other session) (?:is|are) (?:running|active))\b"
    rf"(?=[^;]*\b(?:{_MACHINE}|{_MEASURE}|meanwhile)(?!\w)|\W*$)",
    r"(?P<hit>\b(?:keep|keeps|stay|leave) (?:[^\s,;:]+ ){0,3}?(?:sessions?|agents?|tests|builds|work) "
    r"(?:quiet|idle|paused))\b(?=[^;]*\b(?:measur|benchmark|machine)|\W*$)",
    rf"(?P<hit>\b(?:do not|don't|dont|never|must not|may not) (?:run|start|launch) (?:anything|(?:any|other)"
    rf"(?: other)?(?: heavy)? {_HEAVY})(?: else)? (?:[^\s;:,]+ ){{0,3}}?on (?:this|the) {_MACHINE})",
    # another session's measuring: a wait for its end, or work that starts only then
    rf"(?P<hit>\b(?:{_WAIT}|until|till) {_FEW}{_OTHER} (?:[^\s,;:]+ ){{0,4}}?{_MEASURE})",
    rf"(?P<hit>\b(?:{_WAIT}|until|till) (?:the |all )?{_MEASURE} (?:[^\s,;:]+ ){{0,2}}?(?:of|in|by) {_OTHER})",
    rf"(?P<hit>\b{_LINK} (?:[^\s,;:]+ ){{0,2}}?{_OTHER} (?:[^\s,;:]+ ){{0,3}}?(?:{_MEASURE}{_ENDED}|has measured))\b"
    rf"(?=[^;]*\b{_STARTS}\b[^;]*\b{_LOAD}\b)",
    rf"(?P<hit>\b{_STARTS} (?:[^\s,;:]+ ){{0,3}}?{_LOAD}\b[^;:]{{0,90}}? (?:once|when|after|as soon as) {_OTHER} "
    rf"(?:[^\s,;:]+ ){{0,2}}?"
    rf"(?:(?:finished|done|stopped|through with) {_MEASURE}|{_MEASURE}{_ENDED}|has measured))",
    rf"(?P<hit>\b(?:check|see|ask|asks|tell|wait) (?:[^\s,;:]+ ){{0,3}}?(?:whether|if|when|until|once) "
    rf"(?:[^\s,;:]+ ){{0,4}}?{_MEASURE}{_ENDED})\b(?=[^;]*\b{_STARTS}\b[^;]*\b{_LOAD}\b)",
    rf"(?P<hit>\b(?:{_WAIT}|no(?! (?:need|reason))|nothing|stop|not (?:run|start)|don't (?:run|start)|"
    rf"never (?:run|start)) "
    rf"(?:[^;:]{{0,90}}?\b)?{_HEAVY}\b[^;:]{{0,90}}? (?:(?:while|during|until|till) (?:[^\s,;:]+ ){{0,4}}?{_MEASURE}"
    rf"(?:{_ENDED}|(?=\s*(?:$|[,.)])))|before (?:[^\s,;:]+ ){{0,4}}?{_MEASURE}{_ENDED}))",
    rf"(?P<hit>\b(?:{_WAIT}|no|nothing|not (?:run|start)|don't (?:run|start)) "
    rf"(?:[^;:]{{0,90}}?\b)?{_LOAD}\b[^;:]{{0,90}}? "
    rf"(?:until|till) {_OTHER} (?:is |has |are |have )?(?:done|finished|through|ready))(?=\W*$|[.,)])",
    rf"(?P<hit>\b(?:wait|waits|waiting) for {_OTHER} (?:go|ok|okay|signal|word|answer|message))\b(?=[^;]*\b{_LOAD}\b)",
    r"(?P<hit>\b(?:nothing|no) heavy (?:[a-z]+ )?(?:until|till|before) (?:you|they|the other \w+) "
    r"(?:have |has )?(?:answer|repl|say|said|confirm|agree|finish|are done|report)\w*)",
    rf"(?P<hit>\b{_WAIT} {_FEW}{_LOAD}\b[^;:]{{0,60}}? "
    rf"(?:until|till) [^;:]{{0,60}}?(?:done|finished|through) (?:with )?"
    rf"{_MEASURE})",
    rf"(?P<hit>\b{_LOAD} (?:only )?(?:start|starts|begin|run|resume) (?:only |again )?(?:after|once|when) "
    rf"(?:[^\s,;:]+ ){{0,3}}?{_MEASURE}{_ENDED})\b",
    # a clock time gates no work
    rf"(?P<hit>\b(?:no|nothing|(?:do not|don't|never) (?:run|start|launch)) (?:[^\s,;:]+ ){{0,3}}?{_LOAD} "
    rf"(?:[^\s,;:]+ )?(?:before|until|till) {_CLOCK})\b",
    rf"(?P<hit>\b{_LOAD} (?:is |are |stays? )?(?:on hold|held|paused) (?:until|till) {_CLOCK})\b",
    r"(?P<hit>\b(?:ask|asks|asking|tell|tells|telling) (?:the |every |all |any )?(?:other|another) "
    r"(?:sessions?|leaders?) to (?:pause|hold|stop|wait|be quiet|keep quiet))\b",
))

# a server, a printer or a staff member's device is no machine that work runs on
_MAY = (
    r"máy(?! (?:chủ|in|ảo|khách|quét|pos|móc|ảnh|bay|giặt|lạnh|nhân viên|thợ|(?:tính )?tiền|bán|lẻ|thu ngân))"
    r"(?: tính| này| kia)?")
_YEN = r"(?:rảnh|yên|trống(?! (?:lịch|chỗ|giờ))|nhàn|nghỉ|không bận|hết bận|nhẹ tải|hết tải)"
_FILLER = r"(?:(?:đã|đang|được|thật|thực|sự|hoàn|toàn|sẽ|lại|phải|cần|là|của|tôi|mình|em|anh|thêm|dev) ){0,3}?"
_KIA = r"(?:phiên|session|bên|leader|máy) (?:kia|khác|đó|bên kia|còn lại|nọ|ấy)"
_DO = r"(?:đo|benchmark)\b(?! (?:[^\s,;:.]+ ){0,2}?(?:chiều|kích|ảnh|cỡ|khoảng cách|bề)\b)"
_NANG = r"(?:tests?|kiểm thử|build|bản dựng|lint|docker|e2e|suite|đo|benchmark|việc nặng|lệnh nặng)"
_CHO = r"(?:chờ|đợi|cần|giữ|để|canh|đến khi|tới khi|cho đến|cho tới|đến lúc|phải có|yêu cầu)"
_KHI = r"(?:khi nào|khi|lúc nào|lúc|sau khi|trong khi|trong lúc)"
_VAI = r"(?:[^\s,;:.]+ )"
_VIETNAMESE = tuple(Re(pattern) for pattern in (
    rf"(?P<hit>\b{_CHO} {_VAI}{{0,7}}?{_MAY} {_FILLER}{_YEN})\b",
    rf"(?P<hit>\b{_KHI} {_VAI}{{0,3}}?{_MAY} {_FILLER}{_YEN})\b(?=[^;]*\b(?:chạy|báo|{_NANG})\b)",
    rf"(?P<hit>\b(?:chạy|báo|{_NANG})\b[^;]*? {_KHI} {_VAI}{{0,3}}?{_MAY} {_FILLER}{_YEN})\b",
    rf"(?P<hit>\b(?:chạy|{_NANG}) {_VAI}{{0,4}}?(?:trên|ở|lúc) {_MAY} {_FILLER}{_YEN})\b",
    rf"(?P<hit>\b{_MAY} (?:phải|cần|nên) {_VAI}{{0,2}}?{_YEN})\b",
    r"(?P<hit>(?<!vui lòng )(?<!xin )\bgiữ (?:chỗ |riêng |nguyên )?máy(?! (?:chủ|in|ảo|khách|quét|pos|ảnh)))\b",
    rf"(?P<hit>\b(?:chờ|đợi|cần|giữ|trong|hết|có) {_VAI}{{0,3}}?(?:khoảng|giai đoạn|thời gian|lúc) yên"
    r"(?: tĩnh| lặng)?)\b",
    rf"(?P<hit>\b(?:chờ|đợi|đến khi|tới khi|cho đến|để|nhường) {_VAI}{{0,4}}?{_KIA} {_VAI}{{0,4}}?{_DO})",
    rf"(?P<hit>\b(?:chờ|đợi|đến khi|tới khi|cho đến|khi nào|sau khi|khi) {_VAI}{{0,2}}?{_KIA} "
    rf"{_VAI}{{0,3}}?(?:trả|nhả|nhường|dùng xong) máy)\b",
    rf"(?P<hit>\b(?:chờ|đợi) {_KIA} (?:làm |chạy )?xong)\b(?=[^;]*\b{_NANG}\b)",
    rf"(?P<hit>\b{_NANG}\b[^;]*? (?:chờ|đợi|đến khi|tới khi|cho đến|khi) {_VAI}{{0,2}}?(?:phiên|lượt|bản) "
    rf"{_DO} {_VAI}{{0,3}}?(?:xong|kết thúc))\b",
    rf"(?P<hit>\b(?:chờ|đợi|đến khi) (?:phiên|lượt) {_DO} {_VAI}{{0,4}}?(?:xong|kết thúc))\b(?=[^;]*\b{_NANG}\b)",
    rf"(?P<hit>\b{_NANG}\b[^;]{{0,60}}? \(?sau khi {_VAI}{{0,2}}?{_KIA} {_VAI}{{0,2}}?{_DO})",
    rf"(?P<hit>\bnhường (?:máy |chỗ )?cho (?:lượt |bản |buổi |phiên )?{_DO})",
    rf"(?P<hit>\bkhông (?:chạy |có |cho )?{_VAI}{{0,2}}?(?:gì|nào|việc) khác {_VAI}{{0,3}}?(?:trên |ở )?{_MAY})\b",
    rf"(?P<hit>\b(?:bảo|nhờ|yêu cầu|kêu) {_VAI}{{0,2}}?{_KIA} {_VAI}{{0,2}}?(?:dừng|chờ|đợi|hoãn))\b",
))

# somebody else measures, or the machine is busy
_TAKEN = tuple(Re(pattern) for pattern in (
    rf"(?P<hit>\b{_OTHER} (?:is |are |will be )?(?:still |now |currently |also )?"
    rf"(?:measures?|measuring|benchmarks?|benchmarking|profiles|profiling)\b{_NO_LAYOUT})",
    rf"(?P<hit>\b(?:i am|i'm|we are|we're|mine is|while i|while we) (?:still |now )?{_MEASURE})",
    r"(?P<hit>\b(?:measurement|benchmark|measuring|perf run)s? (?:is |are )?(?:still |now )?"
    r"(?:runs|running|in progress|under ?way|ongoing|going on))\b(?! (?:the|its|each|every|with|through|as|\d))",
    r"(?P<hit>\b(?:because of|due to|during|for the sake of) (?:the |a |an |another |your |my |that )?"
    rf"(?:[a-z\d]+ )?(?:measurement|benchmark|measuring|perf run)s?)\b{_NO_LAYOUT}",
    rf"(?P<hit>\b(?:{_MACHINE} (?:is |stays |gets )(?:still |now |too |already |currently |very |fully )?"
    r"(?:busy|loaded|taken|in use|occupied|under load|not (?:yet )?(?:free|idle|quiet))|busy machine))\b",
    rf"(?P<hit>\b{_KIA} (?:đang |còn |vẫn |sẽ )*{_DO})",
    r"(?P<hit>\b(?:the|an?) (?:[a-z\d]+ )?(?:agent|developer|leader|task) is (?:still |now )?"
    rf"(?:measuring|benchmarking|profiling)\b{_NO_LAYOUT})",
    r"(?P<hit>\b(?:performance|speed) is (?:still |now )?being (?:measured|benchmarked|profiled))\b",
    rf"(?P<hit>\b{_KIA} (?:đang |còn |vẫn )*(?:cần|dùng|giữ|chiếm|mượn) máy)\b",
    rf"(?P<hit>\b{_MAY} (?:đang |còn |vẫn |quá |rất )*(?:bận|nặng tải|quá tải|chưa rảnh|không rảnh))\b",
    rf"(?P<hit>\bvì (?:đang |còn |vẫn )+{_DO})",
))
# others at work on the machine are a fact of every run: only a hold in the same sentence takes them as its reason
_SHARED = (Re(
    r"(?P<hit>\b(?:other|another|two|several) (?:sessions?|leaders?) (?:works?|runs?|uses?|are working|is working) "
    rf"(?:[^\s,;:]+ ){{0,2}}?on (?:this|the) {_MACHINE})"),)
_WORDS = r"(?:(?!(?:not|never|no|cannot|until|till|for|after|before|while|không|khỏi)\b)[^\s,;:]+ )"
# "no tests were added" tells of the tests, "no tests are started" holds them
_TOLD = (
    r"(?! (?:(?:were|was|are|is|has|have|had|may|can|will)\b(?! (?:be |been )?(?:run|started|allowed))|fail\w*|errors?"
    r"|warnings?|exists?|changes?|changed|needed|cover\w*|use\w*|affected|of yours|files?|cases?|data)\b)")
_HELD = tuple(Re(pattern) for pattern in (
    rf"(?P<hit>\b(?:no|nothing) (?:(?!need\b|reason\b)[a-z]+ ){{0,2}}?{_LOAD})\b{_TOLD}",
    # "do not run the full suite" splits the work with qc, whoever measures
    r"(?P<hit>\b(?:do not|don't|dont|never|must not|may not|cannot) (?:run|start|launch|trigger|begin|kick off) "
    rf"(?!the (?:full|whole))(?:[^\s,;:]+ ){{0,4}}?{_LOAD})\b{_TOLD}",
    r"(?P<hit>\b(?:hold|holds|holding|pause|pauses|postpone|defer|delay|stop|suspend) (?:off )?"
    rf"{_WORDS}{{0,3}}?{_LOAD})\b",
    rf"(?P<hit>\b(?:wait|waits|waiting) for (?:my|our|{_OTHER}) (?:go|ok|okay|signal|word|answer|message))\b",
    rf"(?P<hit>\b(?:wait|waits|waiting) with {_WORDS}{{0,3}}?{_LOAD})\b",
    rf"(?P<hit>\b{_LOAD} {_WORDS}{{0,4}}?(?:on hold|held|paused|postponed|deferred|waits?|waiting))\b",
    rf"(?P<hit>\bleave (?:the |your |all |any )*{_LOAD} (?:alone|for (?:now|later)))\b",
    r"(?P<hit>\bread(?:ing)?(?:,| and|/|,? or)? ?search(?:ing)?(?: (?:the )?code)? only)\b",
    r"(?P<hit>\bonly read(?:ing)?(?:(?:,| and|/) ?search(?:ing)?)?)\b",
    r"(?P<hit>\bonly (?:light|static) (?:work|commands|checks))\b",
    r"(?P<hit>\b(?:chưa|không|đừng|khoan|dừng|ngừng|tạm dừng|hoãn|tạm hoãn|giữ|chờ|đợi) (?:chạy |khởi động |cho )?"
    rf"(?:(?!vì |do |cần |phải |hoãn |dừng |chờ |đợi )[^\s,;:.]+ ){{0,2}}?{_NANG})\b",
    rf"(?P<hit>\b{_NANG} (?:(?!không |đừng |khỏi |vẫn )[^\s,;:.]+ ){{0,3}}?(?:hoãn|tạm dừng|chờ|đợi|để sau))\b",
))

_NOT = Re(
    r"\b(?:never|not|no|nor|neither|nobody|without|cannot|(?:do|does|did|is|are|was|were|wo|ca|must|need|should"
    r"|could|would|has|have)n'?t|no longer"
    r"|instead of|rather than|(?<!the )(?:stop|ends?)|stopped|cancel|cancels|cancelled"
    r"|lift|lifts|lifted|drop|drops|dropped|ignore|forget|waited)\b")
# a negation followed by one of these still holds the work: "do not start before", "nothing without"
_STILL_HOLDS = Re(
    r"\b(?:during|until|till|without|while|unless|except|outside|before|in (?:the|this|my|your)|start\w*"
    r"|launch\w*|begin\w*|running|because|since|so|then|therefore|please)\b|\w+ and $|(?:\S+ ){8}")
_ASKS_WHEN = Re(r"\b(?:until|till|when|once|whether|as soon as|after)\b")
_LISTED = Re(
    r"^\W*(?:and |so |but )?(?:never|no (?:session|agent|leader|one|brief|message|task|check|measurement|command)"
    r"|nobody|neither|do not|don't|not) (?:[\w/]+ ){0,3}?(?:reserv|declar|ask|wait|hold|need|requir|keep|paus|is|are)")
_NEW_SUBJECT = Re(r"\b(?:i|we|you|it|they|please|but|so|then|until|till)\b")
_KHONG = Re(
    r"\b(?:không|khỏi|đừng|chẳng|chả|cấm|chưa bao giờ|không ai|bỏ|hết|thôi)(?: (?!chạy|bắt|làm|khởi|build|test)[^\s]+)"
    r"{0,3} ?$")
_KHONG_FIRST = Re(r"^(?:không|bảo) ")
_OVER = Re(
    r"^\W{0,3}(?:(?:is|has|was|are|now|already|been) ){0,3}(?:over|ended|done|finished|gone|lifted|cancelled|not needed"
    r"|unnecessary)\b")
_PERIOD_OVER = Re(
    r"\bquiet (?:period|stretch|window|slot|spell) (?:is |has |now )*(?:over|ended|finished|lifted|done)\b")
_ABOUT_PERIOD = Re(r"\b(?:after|during|before|in|of) (?:the |our |this )?$")
# "a quiet machine is faster" tells a fact, "a quiet machine is needed" asks for one
_FACT_AFTER = Re(
    r"^ (?:is|takes|gives|would|does)\b(?!(?: \w+)? (?:need|requir|necess|must|essential|a must|important))")
_FACT_BEFORE = Re(r"\b(?:because|although|even though)(?: \w+)? $")
_WAIT_BEFORE = Re(rf"\b(?:{_WAIT}|until|till|when|once|whether|after|as soon as|if)\b[^;:]*$")
_HOLD_BEFORE = Re(rf"\b(?:{_WAIT}|until|till|needs?|keep)\b[^;:]*$|\b(?:no|not|nothing|\w+n't)\b[^;:]*$")
_DEBOUNCE = Re(r"\bdebounc\w*|\bthrottl\w*|\b\d+ ?(?:ms|milliseconds|s|sec|seconds)\b")
# a request that is told together with its refusal, or a question
_REQUESTED = Re(r"\b(?:asks?|asked|wants?|wanted|requests?|requested|xin|bảo|nhờ|yêu cầu|đòi|muốn)\b")
_REFUSED = Re(
    r"\b(?:i|we|tôi|mình|em) (?:have |had |đã )?(?:refused|declined|said no|từ chối)\b(?! (?:to|chạy)\b)")
_ASKED = Re(r"\bhỏi (?:tôi |mình |em |xem |là )*$")

_LEVEL = r"(?:cpu|ram|memory|load)\b[^;]{0,90}?\b(?:9\d|100) ?(?:%|percent|per cent)"
_GATE = Re(
    rf"\b{_LEVEL}|\b(?:over|above|at|past|reach\w*|under|below) the gate\b|`?queue:`? line|\balarm\b"
    r"|\bswap\b[^.;]{0,40}?(?:pressure|used|full|\d ?%)|\bmemory pressure\b"
    r"|\buser (?:calls?|called|says?|said|finds?|reports?|reported)\b[^.;]{0,40}?\b(?:slow|sluggish|lag\w*|freez\w*)"
    r"|\brun-heavy\.sh`? (?:itself )?(?:waits?|starts?|holds?|queues?|decides?|lets?|keeps?)\b"
    r"|(?:anh|người dùng|user|bạn) (?:bảo|nói|báo|kêu|thấy)[^.;]{0,30}?(?:chậm|lag|đơ|giật)"
    r"|\b(?:vượt|quá|tới|chạm|dưới) ngưỡng\b")
# "the machine is under 90 %, still wait" names the gate and does not use it
_HAS_ROOM = Re(
    r"(?:^|[,;:(]|\bbut\b)(?:(?!\b(?:until|till|once|when|khi|đến)\b)[^,;:(])*\b(?:under|below|dưới) "
    r"(?:the gate|\d+ ?%|ngưỡng)")
_READING = Re(rf"\b{_LEVEL}|\balarm\b|\bswap\b[^.;]{{0,40}}?(?:pressure|used|full)|\buser calls? the \w+ slow")
_GENERAL = Re(r"\b(?:while|when|if|waits?|starts?|under|below|only|gate)\b")
_NOT_NOW = Re(r"\b(?:fine|ok|okay|once|was|were|earlier|yesterday|no problem|anyway)\b")
_QUEUED = Re(
    r"\b(?:machine|máy)\b[^;.]{0,30}?\b(?:9\d|100) ?%|\bqueued?\b|\bxếp hàng\b|\bhàng đợi\b|\brun-heavy\.sh\b")
_OWN_REASON = Re(
    r"\bcost-\d|\breview\b|\bduyệt\b|\bvì chưa\b"
    r"|\b(?:before|until|for) (?:the |t\d+)(?![^;]*\b(?:session|leader|machine|measur|benchmark))"
    r"[^;]*\b(?:build|review|tests?|done|ready|reviewed)\b")
# what a full gate in the next sentence explains: a wait for a free machine, never a quiet or a reserved one
_FREE_WAIT = Re(r"\b(?:free|idle|unloaded|clear|busy|loaded|load|rảnh|trống|bận|tải)\b")
_MORE_THAN_FREE = Re(r"\b(?:quiet|silent|undisturbed|reserv\w*|keep\w*|leave|yên|giữ)\b")

_ORDERED = Re(
    r"\buser(?: has| have| had| explicitly)* (?:asked|ordered|told|instructed|requested)\b"
    r"(?: (?!so\b|then\b)[^\s,;:.]+){0,8}[ (]*$"
    r"|\buser(?:'s)? (?:order|request|instruction)(?: is)?(?: to)?:? ?(?:[^\s,;:.]+ ){0,3}$"
    r"|(?:anh|người dùng|user|bạn) (?:đã )?(?:yêu cầu|bảo|ra lệnh|dặn|lệnh)(?: [^\s,;:.]+){0,5} ?$")
_ORDER_AFTER = Re(
    r"\b(?:as|because|since|by|on|at|per|\() ?(?:the )?user(?:'s)? (?:has |have |had |explicitly )*(?:asked|ordered"
    r"|told|instructed|requested|order|request|instruction)\b"
    r"|\buser ordered (?:it|this|that)\b|theo (?:lệnh|yêu cầu)(?: của)? (?:anh|người dùng|user|bạn)"
    r"|(?:anh|người dùng|user) (?:đã )?(?:yêu cầu|ra lệnh) (?:vậy|thế|như)")
_YOU_ORDERED = Re(
    r"\b(?:as|because|since) you (?:asked|ordered|told|requested|instructed)\b"
    r"|\bat your (?:request|order)")

_CONFLICT = Re(
    r"\b(?:same|one|shared|single|its|their|test) (?:[a-z]+ ){0,2}?(?:database|db|stack|schema|port|browser|emulator"
    r"|simulator|device|worktree|tree|data|account|tenant|container|redis)\b")
_ANY_MACHINE = Re(rf"\b{_QUIET} (?:machine|period|stretch|window|slot|spell)|\b{_MACHINE}")
_EXPLAINS = Re(
    r"\b(?:guard|rule|cost-36|luật|quy tắc)\b[^;]*?\b(?:den(?:y|ies|ied)|refus\w+"
    r"|forbid\w*|forbade|reject\w*|never|not allowed|only reason|no reason|against|broke|breaks|matches|catches|cấm"
    r"|chặn|không cho|từ chối|vi phạm|sai)\b"
    r"|\b(?:is|are|gets?) (?:denied|refused|rejected|forbidden|not allowed|sent back)\b"
    r"|\b(?:denied|refused|forbidden|not allowed|rejected|allowed|cấm|chặn)\b[^;{]{0,40}?:")
_PAST = Re(
    r"\b(?:earlier|yesterday|previously|used to|in the last run|in that run|in a real run|for about \w+ hours?|trước đó"
    r"|hôm qua|lúc trước|hồi nãy|lúc nãy|từng|vừa rồi)\b")
_HAD = Re(r"\b(?:was|were) (?:held|paused|waiting)\b[^;]*\bhad\b")

_QUOTED = Re(r"\"([^\"\n]*)\"|“([^”\n]*)”|«([^»\n]*)»|`([^`\n]*)`")
_WAITS_FOR_QUOTE = Re(
    rf"\b(?:{_WAIT}|until|till|need|needs|chờ|đợi|cần) (?:[^\s,;:.]+ ){{0,4}}$")
_MENTIONS = Re(
    r"\b(?:e\.g\.?|examples?|such as|phrases?|wordings?|words?|text|titled?|called|named|says?|saying|said|wrote"
    r"|writes?|briefed|saw|traded|den(?:y|ies|ied)|refus\w+|reject\w+|forbid\w*|allow\w*|pass(?:es|ed)?|match\w*"
    r"|patterns?|quot\w+|test cases?|guard|rules?|ví dụ|câu|chữ|cụm từ)\b")
_NEW_BLOCK = Re(r"^\s*(?:[-*+>|#]|\d+[.)]\s|[a-z][.)]\s|```|$)")
_SENTENCE = Re(r"(?<=[.!?])[\"”)*]*\s+|;\s+|\s\|\s|(?<=\|)\s")
_LITERAL_BREAK = Re(r"\\[nrt]")
_CODE_JOIN = Re(r"[\"`]\s*(?:\+\s*)?[\"`]|(?<!\w)'\s*\+\s*'|(?<!\w)'|'(?!\w)|[\"`+]")
_MARKS = Re(r"\*+|(?<!\w)_+|_+(?!\w)")
# a tag such as "(P1)" cuts no clause
_TAG = Re(r" \([^\s()]{1,12}\)")
# a sentence with none of these holds nothing: most of a long text is left at this one search
_HINT = Re(
    rf"quiet|silent|undisturbed|{_MACHINE}|measur|benchmark|profiling|timing|perf run|nothing|nobody|no one"
    r"|\bno other\b|\bload\b|session|leader|\bmine is\b|\d[:h]\d|máy|yên|phiên|lượt|\bbên\b|\bđo\b")
_LONGEST = 500  # characters judged at once; the patterns take more than linear time
_CLAUSE = Re(r"[,:()–—]|\s-\s|\b(?:but|and then)\b")


def _blocks(text):
    """The text's paragraphs, list items and table rows, each as one line."""
    block = []
    for line in text.splitlines():
        if block and _NEW_BLOCK.match(line):
            yield " ".join(block)
            block = []
        block.append(line.strip().lstrip("#>-*+ "))
    if block:
        yield " ".join(block)


def _sentences(block):
    for sentence in _SENTENCE.split(block):
        sentence = " ".join(_MARKS.sub("", sentence).split())
        while len(sentence) > _LONGEST:
            cut = sentence.rfind(" ", 1, _LONGEST)
            cut = cut if cut > 0 else _LONGEST
            yield sentence[:cut]
            sentence = sentence[cut:].lstrip()
        yield sentence


def _without_mentions(sentence):
    """The sentence with its quoted words, or without them where they are only named: an example, a report."""
    outside = _QUOTED.sub(" ", sentence)
    if not any(c.isalnum() for c in outside):
        return ""
    named = _MENTIONS.search(outside)

    def words(m):
        waited = _WAITS_FOR_QUOTE.search(sentence[:m.start()])
        return " … " if named and not waited else " %s " % next(g for g in m.groups() if g is not None)

    return _QUOTED.sub(words, sentence)


def _read(text, code, to_user):
    """(paragraph number, sentence as judged) of every sentence; an explained or past one is empty."""
    for number, block in enumerate(_blocks(text)):
        for sentence in _sentences(block):
            if not code:
                sentence = " ".join(_without_mentions(sentence).split())
            sentence = _TAG.sub("", sentence)
            if _EXPLAINS.search(sentence) or _HAD.search(sentence) or to_user and _PAST.search(sentence):
                sentence = ""
            yield number, sentence


def _negated(before, hit):
    clause = before[max([m.end() for m in _CLAUSE.finditer(before)], default=0):]
    listed = _LISTED.match(before)
    if listed and not _NEW_SUBJECT.search(before[listed.end():]):
        return True
    found = list(_NOT.finditer(clause))
    if found:
        last = found[-1]
        if last[0] == "without" and len(found) > 1:
            return False
        if not _STILL_HOLDS.search(clause[last.end():]) and not _ASKS_WHEN.search(clause[:last.start()]):
            return True
    return bool(_KHONG.search(clause)) and not _KHONG_FIRST.match(hit)


def _lifted(sentence, m, to_user):
    """Whether the matched words are negated or the user's own order."""
    before, after = sentence[:m.start("hit")], sentence[m.end("hit"):]
    return bool(
        _negated(before, m["hit"]) or _ORDERED.search(before) or _ORDER_AFTER.search(after)
        or to_user and _YOU_ORDERED.search(sentence))


def _one_stack(text):
    return bool(_CONFLICT.search(text)) and not _ANY_MACHINE.search(text)


def _excused(sentence, m, to_user, period_over):
    before, after, hit = sentence[:m.start("hit")], sentence[m.end("hit"):], m["hit"]
    if hit.startswith("quiet"):
        waits = _WAIT_BEFORE.search(before)
        if _OVER.match(after) and not waits or _DEBOUNCE.search(sentence):
            return True
        if period_over and _ABOUT_PERIOD.search(before) and not _HOLD_BEFORE.search(before):
            return True
        if "machine" in hit and _FACT_AFTER.match(after) and not waits:
            return True
    if hit.startswith(("nothing", "no ")) and _FACT_BEFORE.search(before) or _ASKED.search(before):
        return True
    return _lifted(sentence, m, to_user) or _one_stack(sentence)


def _part(patterns, sentence, to_user):
    """The first words of `sentence` that say one part of a hold."""
    return next((m["hit"].strip() for pattern in patterns for m in pattern.finditer(sentence)
                 if not _lifted(sentence, m, to_user)), None)


def _in_two_parts(sentence, others, to_user):
    """The words of a hold for which `sentence` gives the reason, while it or one of `others` holds the work. A
    sentence about the queue tells what run-heavy.sh does, and another one can hold the work for a reason of its own."""
    if _QUEUED.search(sentence):
        return None
    taken = _part(_TAKEN, sentence, to_user)
    reason = taken or _part(_SHARED, sentence, to_user)
    others = [s for s in others if taken and not _QUEUED.search(s) and not _OWN_REASON.search(s)]
    for held_in in [sentence] + others if reason else ():
        held = _part(_HELD, held_in, to_user)
        both = sentence + " " + held_in
        if held and not _GATE.search(both) and not _one_stack(both):
            return "%s … %s" % (reason, held)
    return None


def _plain(text):
    return normalize("NFC", text).replace("’", "'").replace("\xa0", " ").lower()


def holds(text, code=False, to_user=False, title=""):
    """The words of every hold in `text`. `code`: a script, whose quotes only delimit its prompts. `to_user`: a message
    to the user, where "you" is the user and the past can be told. `title`: the summary sent with the text, which can
    hold the work for a reason the text gives."""
    text = _plain(text)
    if code:
        text = _CODE_JOIN.sub("", _LITERAL_BREAK.sub("\n", text))
    if not _HINT.search(text):
        return []
    read = list(_read(text, code, to_user))
    titles = [sentence for _, sentence in _read(_plain(title), False, to_user) if sentence]
    period_over = any(
        not _WAIT_BEFORE.search(s[:m.start()]) for _, s in read for m in _PERIOD_OVER.finditer(s))
    found = []
    for n, (block, sentence) in enumerate(read):
        if not sentence or not _HINT.search(sentence):
            continue
        near = [(b, s) for b, s in read[max(n - 1, 0):n] + read[n + 1:n + 2] if s]
        hit = None
        if not _GATE.search(sentence) or _HAS_ROOM.search(sentence):
            hit = next((m["hit"].strip() for pattern in _ENGLISH + _VIETNAMESE for m in pattern.finditer(sentence)
                        if not _excused(sentence, m, to_user, period_over)), None)
        if hit and _REQUESTED.search(sentence) and any(_REFUSED.search(s) for _, s in [(block, sentence)] + near):
            continue
        hit = hit or _in_two_parts(sentence, [s for b, s in near if b == block] + titles, to_user)
        if not hit:
            continue
        full = any(b == block and _READING.search(s) and not _GENERAL.search(s) and not _NOT_NOW.search(s)
                   for b, s in near)
        if not full or not _FREE_WAIT.search(hit) or _MORE_THAN_FREE.search(hit):
            found.append(hit)
    return found
