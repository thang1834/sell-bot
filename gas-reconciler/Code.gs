/**
 * sell-bot GAS reconciler (one deployment per shop).
 *
 * Contract: docs/03-backend-data/payment-vcb-hybrid.md in the sell-bot repo.
 * sell-bot POSTs a signed JSON payment check; this script verifies the
 * HMAC-SHA256 signature, timestamp freshness and nonce replay, logs in to
 * Vietcombank with credentials kept in Script Properties, scans recent
 * transaction history and returns ONLY the transaction matching the
 * payment_code (matched / not_found / error). It never delivers goods,
 * never credits a wallet and never returns the full history.
 *
 * Required Script Properties:
 *   SHARED_SECRET   shared secret also stored (encrypted) in sell-bot
 *   SHOP_CODE       shop slug in sell-bot, e.g. "trial-shop"
 *   VCB_USER        Vietcombank login username (phone number)
 *   VCB_PASS        Vietcombank login password
 *   VCB_ACC         Vietcombank account number receiving transfers
 *   VCB_BASE_URL    bank API base URL (operator-confirmed, no trailing /)
 *   VCB_PUBLIC_KEY_PEM  bank RSA public key, PEM text
 * Optional Script Properties (protocol constants, operator-confirmed
 * against the shop's existing deployment; never hard-code real values):
 *   VCB_STATIC_AUTH, VCB_HASH_SALT, VCB_BROWSER_ID
 */

var MAX_TIMESTAMP_SKEW_SECONDS = 300;
var NONCE_TTL_SECONDS = 600;
var SESSION_TTL_SECONDS = 480;
var PAGE_SIZE = 20;
var MAX_PAGES = 10;
var CRYPTO_JS_URL =
  'https://cdnjs.cloudflare.com/ajax/libs/crypto-js/4.2.0/crypto-js.min.js';
var JSENCRYPT_URL =
  'https://cdnjs.cloudflare.com/ajax/libs/jsencrypt/3.3.2/jsencrypt.min.js';

function doGet() {
  return jsonResponse({ status: 'ok', service: 'sell-bot-gas-reconciler' });
}

function doPost(e) {
  try {
    var body = parseBody(e);
    var props = PropertiesService.getScriptProperties();
    var secret = props.getProperty('SHARED_SECRET');
    var shopCode = props.getProperty('SHOP_CODE');
    if (!secret || !shopCode) {
      return jsonResponse({ status: 'error', error_code: 'not_configured' });
    }
    var invalid = validateRequest(body);
    if (invalid) {
      return jsonResponse({ status: 'error', error_code: invalid });
    }
    if (String(body.shop_code) !== shopCode) {
      return jsonResponse({ status: 'error', error_code: 'shop_mismatch' });
    }
    if (!verifySignature(body, secret)) {
      return jsonResponse({ status: 'error', error_code: 'invalid_signature' });
    }
    var nowSeconds = Math.floor(Date.now() / 1000);
    if (Math.abs(nowSeconds - Number(body.timestamp)) > MAX_TIMESTAMP_SKEW_SECONDS) {
      return jsonResponse({ status: 'error', error_code: 'stale_timestamp' });
    }
    if (!claimNonce(String(body.nonce))) {
      return jsonResponse({ status: 'error', error_code: 'replayed_nonce' });
    }
    var match = findMatchingTransaction(props, body);
    if (!match) {
      return jsonResponse({ status: 'not_found' });
    }
    return jsonResponse({
      status: 'matched',
      bank_tx_id: match.bank_tx_id,
      amount: match.amount,
      description: match.description,
      transacted_at: match.transacted_at
    });
  } catch (err) {
    var code = err && err.errorCode ? err.errorCode : 'vcb_protocol_error';
    return jsonResponse({ status: 'error', error_code: code });
  }
}

function parseBody(e) {
  if (!e || !e.postData || !e.postData.contents) {
    throw codedError('invalid_request');
  }
  try {
    return JSON.parse(e.postData.contents);
  } catch (err) {
    throw codedError('invalid_request');
  }
}

function validateRequest(body) {
  var fields = ['shop_code', 'payment_code', 'amount', 'created_after',
    'timestamp', 'nonce', 'signature'];
  for (var i = 0; i < fields.length; i++) {
    if (body[fields[i]] === undefined || body[fields[i]] === null ||
        String(body[fields[i]]) === '') {
      return 'invalid_request';
    }
  }
  if (!/^[A-Za-z0-9_-]{4,64}$/.test(String(body.payment_code))) {
    return 'invalid_request';
  }
  if (!(Number(body.amount) > 0)) {
    return 'invalid_request';
  }
  return '';
}

function canonicalString(body) {
  return [body.shop_code, body.payment_code, body.amount, body.created_after,
    body.timestamp, body.nonce].join('|');
}

function verifySignature(body, secret) {
  var raw = Utilities.computeHmacSha256Signature(
    canonicalString(body), secret, Utilities.Charset.UTF_8);
  var expected = bytesToHex(raw);
  return constantTimeEqual(expected, String(body.signature).toLowerCase());
}

function bytesToHex(bytes) {
  var out = '';
  for (var i = 0; i < bytes.length; i++) {
    var value = bytes[i] < 0 ? bytes[i] + 256 : bytes[i];
    out += (value < 16 ? '0' : '') + value.toString(16);
  }
  return out;
}

function constantTimeEqual(a, b) {
  if (a.length !== b.length) {
    return false;
  }
  var diff = 0;
  for (var i = 0; i < a.length; i++) {
    diff |= a.charCodeAt(i) ^ b.charCodeAt(i);
  }
  return diff === 0;
}

function claimNonce(nonce) {
  var cache = CacheService.getScriptCache();
  var key = 'nonce:' + nonce;
  if (cache.get(key)) {
    return false;
  }
  cache.put(key, '1', NONCE_TTL_SECONDS);
  return true;
}

function codedError(code) {
  var err = new Error(code);
  err.errorCode = code;
  return err;
}

function jsonResponse(payload) {
  return ContentService
    .createTextOutput(JSON.stringify(payload))
    .setMimeType(ContentService.MimeType.JSON);
}

/* ------------------------------------------------------------------ */
/* Vietcombank login + history (protocol shape of the predecessor;    */
/* constants come from Script Properties, confirmed by the operator)  */
/* ------------------------------------------------------------------ */

var librariesLoaded = false;
var clientKey = null;

function loadLibraries() {
  if (librariesLoaded) {
    return;
  }
  // CryptoJS (AES) and JSEncrypt (RSA) are not built into Apps Script.
  eval(UrlFetchApp.fetch(CRYPTO_JS_URL).getContentText());
  eval(UrlFetchApp.fetch(JSENCRYPT_URL).getContentText());
  librariesLoaded = true;
}

function getClientKey() {
  if (!clientKey) {
    clientKey = new JSEncrypt({ default_key_size: 2048 });
    clientKey.getKey();
  }
  return clientKey;
}

function clientPublicKeyBase64() {
  var pem = getClientKey().getPublicKey();
  return pem.replace(/-----[^-]+-----/g, '').replace(/\s+/g, '');
}

function encryptEnvelope(payload, publicKeyPem) {
  var aesKey = CryptoJS.lib.WordArray.random(32);
  var iv = CryptoJS.lib.WordArray.random(16);
  var encrypted = CryptoJS.AES.encrypt(JSON.stringify(payload), aesKey, {
    iv: iv,
    mode: CryptoJS.mode.CBC,
    padding: CryptoJS.pad.Pkcs7
  });
  var body = iv.clone().concat(encrypted.ciphertext);
  var rsa = new JSEncrypt();
  rsa.setPublicKey(publicKeyPem);
  var wrapped = rsa.encrypt(CryptoJS.enc.Base64.stringify(aesKey));
  if (!wrapped) {
    throw codedError('vcb_protocol_error');
  }
  return { d: CryptoJS.enc.Base64.stringify(body), k: wrapped };
}

function decryptEnvelope(envelope) {
  var keyBase64 = getClientKey().decrypt(envelope.k);
  if (!keyBase64) {
    throw codedError('vcb_protocol_error');
  }
  var aesKey = CryptoJS.enc.Base64.parse(keyBase64);
  var raw = CryptoJS.enc.Base64.parse(envelope.d);
  var iv = CryptoJS.lib.WordArray.create(raw.words.slice(0, 4), 16);
  var ciphertext = CryptoJS.lib.WordArray.create(
    raw.words.slice(4), raw.sigBytes - 16);
  var plain = CryptoJS.AES.decrypt(
    { ciphertext: ciphertext }, aesKey,
    { iv: iv, mode: CryptoJS.mode.CBC, padding: CryptoJS.pad.Pkcs7 });
  var text = plain.toString(CryptoJS.enc.Utf8);
  if (!text) {
    throw codedError('vcb_protocol_error');
  }
  return JSON.parse(text);
}

function vcbConfig(props) {
  var config = {
    user: props.getProperty('VCB_USER'),
    pass: props.getProperty('VCB_PASS'),
    account: props.getProperty('VCB_ACC'),
    baseUrl: (props.getProperty('VCB_BASE_URL') || '').replace(/\/+$/, ''),
    publicKeyPem: props.getProperty('VCB_PUBLIC_KEY_PEM'),
    staticAuth: props.getProperty('VCB_STATIC_AUTH') || '',
    hashSalt: props.getProperty('VCB_HASH_SALT') || '',
    browserId: props.getProperty('VCB_BROWSER_ID') || ''
  };
  if (!config.user || !config.pass || !config.account ||
      config.baseUrl.indexOf('https://') !== 0 || !config.publicKeyPem) {
    throw codedError('not_configured');
  }
  return config;
}

function vcbHeaders(config, sessionId) {
  var headers = {
    'Content-Type': 'application/json',
    'X-Channel': 'Web',
    'X-Lim-Id': bytesToHex(Utilities.computeDigest(
      Utilities.DigestAlgorithm.SHA_256, config.user + config.hashSalt,
      Utilities.Charset.UTF_8)),
    'X-Request-Id': Utilities.getUuid().replace(/-/g, '')
  };
  if (config.staticAuth) {
    headers.Authorization = 'Bearer ' + config.staticAuth;
  }
  if (sessionId) {
    headers.SessionId = sessionId;
  }
  return headers;
}

function vcbPost(config, path, payload, sessionId) {
  var response = UrlFetchApp.fetch(config.baseUrl + path, {
    method: 'post',
    contentType: 'application/json',
    headers: vcbHeaders(config, sessionId),
    payload: JSON.stringify(encryptEnvelope(payload, config.publicKeyPem)),
    muteHttpExceptions: true
  });
  if (response.getResponseCode() !== 200) {
    throw codedError('vcb_protocol_error');
  }
  var data;
  try {
    data = JSON.parse(response.getContentText());
  } catch (err) {
    throw codedError('vcb_protocol_error');
  }
  if (data && data.d && data.k) {
    return decryptEnvelope(data);
  }
  return data;
}

function loginVcb(config) {
  var cache = CacheService.getScriptCache();
  var cacheKey = 'vcb-session:' + bytesToHex(Utilities.computeDigest(
    Utilities.DigestAlgorithm.SHA_256, config.user, Utilities.Charset.UTF_8));
  var cached = cache.get(cacheKey);
  if (cached) {
    return JSON.parse(cached);
  }
  // Captcha is intentionally not solved: an empty value mirrors the
  // predecessor. If the bank enforces captcha, login fails with a clear
  // error code and sell-bot reports it instead of silently not matching.
  var data = vcbPost(config, '/authen-service/v1/login', {
    user: config.user,
    password: config.pass,
    captchaToken: '',
    captchaValue: '',
    mid: 6,
    browserId: config.browserId,
    lang: 'vi',
    clientPubKey: clientPublicKeyBase64()
  }, '');
  var sessionId = data.sessionId || data.session_id;
  if (!sessionId) {
    var message = JSON.stringify(data).toLowerCase();
    throw codedError(
      message.indexOf('captcha') !== -1
        ? 'vcb_captcha_required'
        : 'vcb_login_failed');
  }
  var session = { sessionId: String(sessionId), userInfo: data.userInfo || {} };
  cache.put(cacheKey, JSON.stringify(session), SESSION_TTL_SECONDS);
  return session;
}

function clearSession(config) {
  var cache = CacheService.getScriptCache();
  cache.remove('vcb-session:' + bytesToHex(Utilities.computeDigest(
    Utilities.DigestAlgorithm.SHA_256, config.user, Utilities.Charset.UTF_8)));
}

function historyPage(config, session, pageIndex, createdAfter) {
  var from = new Date(createdAfter.getTime() - 24 * 3600 * 1000);
  var data = vcbPost(config, '/bank-service/v1/transaction-history', {
    mid: 14,
    lengthInPage: PAGE_SIZE,
    pageIndex: pageIndex,
    fromDate: Utilities.formatDate(from, 'GMT+7', 'dd/MM/yyyy'),
    toDate: Utilities.formatDate(new Date(), 'GMT+7', 'dd/MM/yyyy'),
    accountNo: config.account,
    accountNumber: config.account,
    browserId: config.browserId,
    lang: 'vi',
    user: config.user,
    sessionId: session.sessionId,
    clientPubKey: clientPublicKeyBase64(),
    cif: session.userInfo.cif,
    clientId: session.userInfo.clientId,
    mobileId: session.userInfo.mobileId
  }, session.sessionId);
  var rows = data.transactions || data.ctMon || [];
  return Array.isArray(rows) ? rows : [];
}

function findMatchingTransaction(props, body) {
  loadLibraries();
  var config = vcbConfig(props);
  var createdAfter = new Date(body.created_after);
  if (isNaN(createdAfter.getTime())) {
    createdAfter = new Date(Date.now() - 7 * 24 * 3600 * 1000);
  }
  var code = String(body.payment_code).toUpperCase();
  for (var attempt = 0; attempt < 2; attempt++) {
    try {
      var session = loginVcb(config);
      for (var page = 0; page < MAX_PAGES; page++) {
        var rows = historyPage(config, session, page, createdAfter);
        for (var i = 0; i < rows.length; i++) {
          var match = matchRow(rows[i], code, createdAfter);
          if (match) {
            return match;
          }
        }
        if (rows.length < PAGE_SIZE) {
          return null;
        }
      }
      return null;
    } catch (err) {
      // A stale cached session gets one fresh login; anything else is a
      // clear error for sell-bot (login/captcha/protocol), never a
      // silent not_found.
      if (attempt === 0 && err.errorCode === 'vcb_protocol_error') {
        clearSession(config);
        continue;
      }
      if (err.errorCode) {
        throw err;
      }
      throw codedError('vcb_history_failed');
    }
  }
  return null;
}

function matchRow(row, code, createdAfter) {
  var description = String(
    row.Description || row.TxnRemark || row.remark || row.MoTa || '');
  if (description.toUpperCase().indexOf(code) === -1) {
    return null;
  }
  var bankTxId = String(
    row.TransactionId || row.transactionId || row.Reference || row.id || '');
  if (!bankTxId) {
    return null;
  }
  var amount = Math.round(Number(
    row.Amount || row.amount || row.AmountOC || 0));
  var transactedAt = parseTransactionTime(
    row.TransactionDate || row.transacted_at || row.Date || '');
  if (transactedAt &&
      transactedAt.getTime() < createdAfter.getTime() - 5 * 60 * 1000) {
    return null;
  }
  return {
    bank_tx_id: bankTxId,
    amount: amount,
    description: description,
    transacted_at: transactedAt ? transactedAt.toISOString() : ''
  };
}

function parseTransactionTime(raw) {
  if (!raw) {
    return null;
  }
  var parsed = new Date(String(raw).replace(' ', 'T'));
  return isNaN(parsed.getTime()) ? null : parsed;
}
