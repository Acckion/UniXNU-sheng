# SPDX-License-Identifier: BSD-2-Clause-Patent
"""RF02 summaries for a single user action. Never emit a log string, path or arbitrary number."""
from collections import Counter, deque
import re

FOCUS = {
    'account': ('account',),
    'store': ('store', 'assets'),
    'cloud': ('cloud',),
    'push': ('notifications',),
}
# These auxiliaries are also busy when idle. They must not evict primary events.
SUPPORT = {'trustd', 'timed', 'securityd', 'containermanagerd', 'akd', 'accountsd',
           'adid', 'nsurlsessiond', 'apsd', 'appleaccountd'}
XPC = re.compile(r'\b(?:xpc_error_connection_(?:invalid|interrupted)|'
                 r'connection (?:to (?:service )?\S{1,120} )?(?:was |has been )?'
                 r'(?:invalidated|interrupted)|could not (?:find|connect to) service|'
                 r'NSCocoaErrorDomain\s+Code=409[79]\b)', re.I)
ENDPOINTS = {
    'appstorecomponentsd': 'appstorecomponentsd.xpc',
    'jetpackassetd': 'jetpackassetd.xpc aps.jetpackassetd',
    'appstored': 'appstored.installcoordination appstored.xpc.storequeue',
    'itunesstored': 'itunesstored.xpc', 'amsaccountsd': 'xpc.amsaccountsd',
    'akd': 'ak.auth.xpc ak.anisette.xpc ak.aps', 'adid': 'adid',
    'accountsd': 'accountsd.accountmanager', 'securityd': 'securityd securityd.ckks',
    'appleaccountd': 'aa.daemon.xpc aa.identity.xpc aa.accountService.xpc aps.appleaccountd',
    'apsd': 'apsd apsd.nsxpc', 'bird': 'bird bird.push', 'cloudd': 'cloudd'
}
PEERS = {'com.apple.' + k: name for name, keys in ENDPOINTS.items() for k in keys.split()}
PEER = re.compile(r'(?<![\w.-])(?:' + '|'.join(map(re.escape, sorted(PEERS, key=len, reverse=True))) +
                  r')(?![\w.-])')
HTTP = re.compile(r'\b(?:HTTP(?:/\d(?:\.\d)?)?(?:[ \t]+status(?:[ \t]+code)?)?|statusCode)'
                  r'(?:[ \t]{0,8}[:=][ \t]{0,8}|[ \t]{1,8})([1-5][0-9]{2})(?!\w|\.\d)', re.I)
HTTP_LABELS = {'401', '403', '404', '408', '429', '500', '502', '503', '504'}
DOMAIN = re.compile(r'\b(NSURLErrorDomain|kCFErrorDomainCFNetwork|AMSErrorDomain|ASDErrorDomain|'
                    r'ASDServerErrorDomain|SKErrorDomain|AKAuthenticationError|AKAppleIDAuthenticationError|'
                    r'AKAuthenticationErrorDomain|ACErrorDomain|CKErrorDomain|CKInternalErrorDomain|'
                    r'NSCocoaErrorDomain|NSPOSIXErrorDomain|NSOSStatusErrorDomain)\b'
                    r'(?:[ \t]{1,8}(?:Code|error)[ \t]{0,4}[=:][ \t]{0,4}(-?[0-9]{1,6})(?!\w|\.\d))?')
URL_ERROR = {'-1001': 'url-timeout', '-1003': 'host-not-found', '-1004': 'cannot-connect',
             '-1005': 'connection-lost', '-1006': 'dns-lookup', '-1009': 'offline',
             '-1200': 'tls-failed', '-1201': 'certificate-date', '-1202': 'certificate-trust',
             '-1204': 'certificate-not-yet-valid'}
FILE_ERROR = {'2': 'missing', '13': 'denied', '1': 'denied', '30': 'read-only', '28': 'no-space'}
MEDIA_CODES = {'1', '203', '306'}
PARENTS = {
    'seed-temp': '/var/mobile/Containers/Temp',
    'seed-mobile-daemon': '/var/mobile/Containers/Data/InternalDaemon',
    'seed-system-daemon': '/var/containers/Data/InternalDaemon',
}
# Classify just the fixed path segment. A daemon container suffix can identify the user.
PARENT_PATHS = {key: re.compile(r'(?<![\w./-])(?:/private)?' + re.escape(value) +
                                r'''(?=$|[/\s"',;:)\]])''') for key, value in PARENTS.items()}
LABELS = {
    'jetpack': r'\b(?:JetPack(?:Asset\w*|Cache\w*)?|app\.jetpack)\b',
    'jetpack-cache': r'\b(?:JetPackCache|jetpack cache|jetpack directory)\b',
    'media-services': r'\b(?:AppleMediaServices|AMSAccount|AMSErrorDomain)\b',
    'media-token-mention': r'\b(?:media token|client token|token request|fetch token)\b',
    'key-not-found': r'\berrSecItemNotFound\b|(?<![\w.])-25300(?!\w|\.\d)',
    'storefront': r'\b(?:storefront|storefrontIdentifier|AMSBag|bagURL|bag request)\b',
    'catalogue': r'\b(?:catalog(?:ue)?|product page|search results|store page)\b',
    'authkit': r'\b(?:AuthKit|AKAppleIDAuthenticationController|AKAuthenticationError)\b',
    'sign-in': r'\b(?:sign[ -]?in|authentication failed|reauthentication)\b',
    'cache': r'\b(?:cache|cache directory)\b',
    'asset-missing': r'\b(?:ENOENT|no such file or directory)\b',
    'access': r'\b(?:access denied|not permitted|EACCES|EPERM|permission denied)\b',
    'failed': r'\b(?:failed|failure|unable to load|could not load|cannot load)\b',
    'no-temporary-directory': r'\b(?:no|without|unavailable)\s+(?:sandbox\s+)?temporary\s+directory\b',
}
MATCH = {k: re.compile(v, re.I) for k, v in LABELS.items()}

# Fixed diagnostics only. A failed Start network request, a failed local call
# at the End step and a later interactive sign-in must not be conflated.
REQUEST = re.compile(r'\b(start|end|sync) provisioning request failed!', re.I)
ACCOUNT_ERRORS = re.compile(r'\b(?:NSURLErrorDomain|kCFErrorDomainCFNetwork)\s+Code\s*=\s*'
                            r'(-[0-9]{1,6})(?!\w|\.\d)', re.I)
LOCAL_RESULT = re.compile(r'\bADIProvisioning(Start|End)\b(?:\(\))? (succeeded|failed)\b', re.I)
LOCAL_END = re.compile(r'\bADIProvisioningEnd\b(?:\(\))?[ \t]+failed[.:]?[ \t]+(?:with[ \t]+)?'
                       r'(?:(?:error|code)[ \t]*[.:=]?[ \t]*){0,2}-43004(?!\w|\.\d)', re.I)
KEYCHAIN_STATE = {
    'keychain-interaction-blocked': r'\berrSecInteractionNotAllowed\b',
    'keychain-service-unavailable': r'\berrSecNotAvailable\b',
    'keychain-missing-right': r'\berrSecMissingEntitlement\b',
    'keychain-item-absent': r'\berrSecItemNotFound\b',
    'keychain-access-rejected': r'\berrSecAuthFailed\b',
}
SECURITY_CODE = {'-25308': 'keychain-interaction-blocked', '-25291': 'keychain-service-unavailable',
                 '-34018': 'keychain-missing-right', '-25300': 'keychain-item-absent',
                 '-25293': 'keychain-access-rejected'}
STORE_PATH = {
    'bag-loaded': r'\b(?:bag load succeeded|bag loaded successfully|successfully loaded (?:the |a )?bag)\b',
    'bag-error': r'\bbag load failed\b',
    'migration-not-required': r'\[Daemon\] no migration required for build\b',
    'migration-needed': r'\[Daemon\] migrations needed\b',
    'migration-unblocked': r'\bdata migration has now completed\b',
    'media-request-missing': r'\bwe did not receive a media token\b',
    'media-request-valid': r'\bwe received a valid media token\b',
    'media-request-encoding-error': r'\btoken request encoding failed\.',
    'media-service-timeout': r'\bpromise timed out\b',
    'media-state-error': r'\bfailed to generate anisette \(type:',
    'media-http-401': r'\bresponse status code is: 401\b',
    'media-http-403': r'\bresponse status code is: 403\b',
    'device-type-error': r'\bAMSFairPlayGetDeviceType: failed to get device type:',
    'account-type-error': r'\b(?:unable to get|unrecognized) account type\b',
    'no-itunes-user': r'\bno iTunes account found\b',
}
FLOW_SKIP = re.compile(r'\bhttps?://\S+|\b(?:token|password|signature|secret|ticket|cookie|authorization|'
                       r'dsid|account|user)\s*[:=]\s*\S+|\bbearer\s+\S+|\S+@\S+', re.I)


def classify_flow(process, message):
    if not isinstance(message, str) or not 0 < len(message) <= 8192 or '\n' in message or '\r' in message:
        return ()
    line = FLOW_SKIP.sub(' ', message)
    tags = set()
    if process in {'akd', 'adid'}:
        req = REQUEST.findall(line)
        local = LOCAL_RESULT.findall(line)
        if len(req) == 1 and not local:
            stage = 'provision-' + req[0].lower() + '-request'
            tags.add(stage + '-failure')
            codes = set(ACCOUNT_ERRORS.findall(line))
            if len(codes) == 1:
                tags.add(stage + '-' + URL_ERROR.get(codes.pop(), 'other-network-error'))
            elif codes:
                tags.add(stage + '-ambiguous-network-error')
        elif len(local) == 1 and not req:
            name, state = local[0]
            tags.add('adi-' + name.lower() + '-' + state.lower())
            if LOCAL_END.search(line):
                tags.add('adi-end-failed-minus-43004')
        elif local or req:
            tags.add('ambiguous-provisioning-stage')
        if 'no temporary directory is accessible.' in line.lower():
            tags.add('temporary-directory-unavailable')
        if re.search(r'\b(?:permission denied|operation not permitted)\b', line, re.I) and re.search(
                r'\b(?:db|database|sqlite\w*|wal)\b', line, re.I):
            tags.add('database-permission-same-line')
    if process in {'akd', 'adid', 'accountsd', 'securityd', 'appleaccountd', 'amsaccountsd'}:
        tags.update(name for name, expr in KEYCHAIN_STATE.items() if re.search(expr, line, re.I))
        if re.search(r'\b(?:SecItem[A-Za-z]+|keychain)\b', line, re.I):
            codes = {code for domain, code in DOMAIN.findall(line) if domain == 'NSOSStatusErrorDomain'}
            if len(codes) == 1 and (code := codes.pop()) in SECURITY_CODE:
                tags.add(SECURITY_CODE[code])
        if re.search(r'\b(?:second.factor (?:UI|alert) (?:presented|shown))\b', line, re.I):
            tags.add('second-factor-presented-mention')
    if process in {'AppStore', 'appstored', 'itunesstored', 'amsaccountsd', 'amsengagementd', 'storekitd'}:
        tags.update(name for name, expr in STORE_PATH.items() if re.search(expr, line, re.I))
    return tuple(sorted(tags))


def classify_line(message):
    """Limit associations to a single row. A mentioned service is not a proven culprit."""
    if '\n' in message or '\r' in message or len(message) > 8192:
        return ()
    tags = {label for label, regex in MATCH.items() if regex.search(message)}
    tags.update(label for label, regex in PARENT_PATHS.items() if regex.search(message))
    if XPC.search(message):
        tags.add('xpc')
        peers = {PEERS[m.group()] for m in PEER.finditer(message)}
        if peers:
            tags.add('mentions-' + next(iter(peers)) if len(peers) == 1 else 'multiple-services')
    http = set(HTTP.findall(message))
    if http:
        code = next(iter(http))
        tags.add('http-multiple' if len(http) > 1 else 'http-' + (code if code in HTTP_LABELS else code[0] + 'xx'))
    for domain, code in DOMAIN.findall(message):
        tags.add(domain)
        if domain in ('NSURLErrorDomain', 'kCFErrorDomainCFNetwork') and code in URL_ERROR:
            tags.add(URL_ERROR[code])
        if domain == 'NSPOSIXErrorDomain' and code in FILE_ERROR:
            tags.add('file-' + FILE_ERROR[code])
        if domain == 'AMSErrorDomain' and code in MEDIA_CODES:
            tags.add('media-code-' + code)
    return tuple(sorted(tags))


class Focus:
    """Count all selected sources. Keep separate early and late events per source."""
    def __init__(self, feature, index):
        self.feature = feature
        self.eligible = {name for name, group in index.items() if group in FOCUS[feature]} | SUPPORT
        self.seen = Counter()
        self.signals = Counter()
        self.positions = {}
        self.counts = Counter()
        self.first = {}
        self.last = {}
        self.ordinal = 0
        self.skipped = 0

    def observe(self, name, message, contexts, flags):
        if name not in self.eligible:
            return
        self.seen[name] += 1
        self.ordinal += 1
        if '\n' in message or '\r' in message or len(message) > 8192:
            self.skipped += 1
            return
        labels = sorted(set(contexts).union(flags, classify_line(message), classify_flow(name, message)))
        if not labels:
            return
        self.counts[name] += 1
        # Keep fixed labels in the middle of a busy source even after event eviction.
        for label in labels:
            key = name + '/' + label
            self.signals[key] += 1
            self.positions.setdefault(key, [self.ordinal, self.ordinal])[1] = self.ordinal
        row = dict(order=self.ordinal, process=name, labels=labels)
        if self.counts[name] <= 8:
            self.first.setdefault(name, []).append(row)
        else:
            self.last.setdefault(name, deque(maxlen=8)).append(row)

    def result(self):
        rows = [r for source in (self.first, self.last) for entries in source.values() for r in entries]
        return dict(feature=self.feature, records=self.seen, signals=self.signals,
                    first_last_order=self.positions,
                    events=sorted(rows, key=lambda r: r['order']),
                    skipped=self.skipped, omitted=sum(self.counts.values()) - len(rows),
                    attribution='single-line-only', outcome='unverified')
