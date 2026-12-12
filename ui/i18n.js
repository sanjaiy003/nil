/* Tamil and Hindi for Nil's main screens.

   Works on what's on screen: any text (or placeholder) that exactly matches an entry is shown in the
   chosen language, and switching back to English restores the original. Sentences with numbers or
   names in them, warnings, results and certificates stay in English, so nothing important is lost in
   translation. Native speakers: please check and improve these. */
const I18N = {
  ta: {
    "Drives & cards": "டிரைவ்கள் & கார்டுகள்", "Drives": "டிரைவ்கள்", "Phones": "போன்கள்", "Laptop": "லேப்டாப்", "Files": "கோப்புகள்",
    "Refresh": "புதுப்பி", "History": "வரலாறு", "Settings": "அமைப்புகள்",
    "Erase it so nothing comes back": "எதுவும் திரும்ப வராதபடி அழிக்கவும்",
    "Erase": "அழி", "Partitions": "பகிர்வுகள்", "Check": "சரிபார்", "What you'll get": "உங்களுக்குக் கிடைப்பது",
    "Method": "முறை", "Recommended": "பரிந்துரை", "Erase drive": "டிரைவை அழி", "Stop": "நிறுத்து",
    "Save certificate": "சான்றிதழைச் சேமி", "Back to this drive": "இந்த டிரைவுக்குத் திரும்பு", "Try again": "மீண்டும் முயல்க",
    "Format": "ஃபார்மேட்", "Verified wipe": "சரிபார்க்கப்பட்ட அழிப்பு", "Best-effort wipe": "இயன்றவரை அழிப்பு",
    "Not clean": "சுத்தமாக இல்லை", "Plug in what you want to erase": "அழிக்க வேண்டியதை இணைக்கவும்",
    "No drives found": "டிரைவ்கள் எதுவும் இல்லை", "No phone connected": "போன் இணைக்கப்படவில்லை",
    "Connect the phone you're selling": "விற்கும் போனை இணைக்கவும்", "Erase several drives": "பல டிரைவ்களை அழி",
    "Done choosing": "தேர்வு முடிந்தது", "Is this drive really empty?": "இந்த டிரைவ் உண்மையில் காலியா?",
    "Quick look": "விரைவுப் பார்வை", "Full check": "முழுச் சரிபார்ப்பு", "Looks empty": "காலியாகத் தெரிகிறது",
    "Not empty": "காலியாக இல்லை", "Mostly blank": "பெரும்பாலும் காலி", "Erase this drive": "இந்த டிரைவை அழி",
    "Do a full check": "முழுமையாகச் சரிபார்", "Back": "பின்செல்", "Erase files, keep the drive": "டிரைவை வைத்துக்கொண்டு கோப்புகளை அழி",
    "Clear deleted files": "நீக்கிய கோப்புகளின் தடயங்களை அழி", "Shred files or folders": "கோப்புகள் அல்லது கோப்புறைகளை நிரந்தரமாக அழி",
    "Choose files": "கோப்புகளைத் தேர்ந்தெடு", "Choose a folder": "கோப்புறையைத் தேர்ந்தெடு", "Shred": "நிரந்தரமாக அழி",
    "Done": "முடிந்தது", "Close": "மூடு", "Didn't finish": "முடியவில்லை",
    "Export as spreadsheet (CSV)": "விரிதாளாகச் சேமி (CSV)", "Open folder": "கோப்புறையைத் திற",
    "Date": "தேதி", "Device": "சாதனம்", "Result": "முடிவு", "Customer / asset": "வாடிக்கையாளர் / சொத்து", "Signed": "கையொப்பம்",
    "Verified": "சரிபார்க்கப்பட்டது", "Best-effort": "இயன்றவரை", "Confirmed": "உறுதிசெய்யப்பட்டது", "By this PC": "இந்தக் கணினி",
    "Your shop or company on certificates": "சான்றிதழ்களில் உங்கள் கடை அல்லது நிறுவனம்", "Name": "பெயர்", "Address": "முகவரி",
    "Phone, email or website": "போன், மின்னஞ்சல் அல்லது இணையதளம்", "Usually erased by": "வழக்கமாக அழிப்பவர்",
    "Choose logo": "லோகோவைத் தேர்ந்தெடு", "Remove": "நீக்கு", "Save": "சேமி", "Your signer code": "உங்கள் கையொப்பக் குறியீடு",
    "Look": "தோற்றம்", "Match my computer": "கணினியைப் போலவே", "Light": "வெளிர்", "Dark": "இருண்ட", "Language": "மொழி",
    "Install Nil on this computer": "இந்தக் கணினியில் Nil-ஐ நிறுவு", "Install": "நிறுவு", "Updates": "புதுப்பிப்புகள்",
    "Help": "உதவி", "Make a support report": "உதவி அறிக்கையை உருவாக்கு", "Privacy": "தனியுரிமை",
    "Make a boot pen drive": "பூட் பென் டிரைவை உருவாக்கு", "Nil Boot is ready on this PC": "Nil Boot இந்தக் கணினியில் தயார்",
    "Use a different file": "வேறு கோப்பைப் பயன்படுத்து", "How Nil knows": "Nil எப்படி அறிகிறது",
    "A quarter": "கால் பங்கு", "Half": "பாதி", "Three quarters": "முக்கால் பங்கு", "All of it": "முழுவதும்",
    "Type an exact size": "சரியான அளவைத் தட்டச்சு செய்",
    "Add customer or asset details to the certificate (optional)": "சான்றிதழில் வாடிக்கையாளர் அல்லது சொத்து விவரங்களைச் சேர் (விருப்பம்)",
    "Customer": "வாடிக்கையாளர்", "Asset tag or invoice": "சொத்துக் குறி அல்லது பில்", "Erased by": "அழித்தவர்",
    "Create partition": "பகிர்வை உருவாக்கு", "Delete partition": "பகிர்வை நீக்கு", "Delete": "நீக்கு", "Drive letter": "டிரைவ் எழுத்து",
    "Extend": "பெரிதாக்கு", "Shrink": "சுருக்கு", "Rename": "பெயர் மாற்று", "File system": "கோப்பு முறைமை",
    "Android": "Android", "iPhone": "iPhone", "Afterwards, make it ready to use": "பிறகு, பயன்படுத்தத் தயார் செய்",
    "Read back every sector afterwards": "பிறகு ஒவ்வொரு பகுதியையும் மீண்டும் படி",
    "Smart erase: skip parts that are already blank": "ஸ்மார்ட் அழிப்பு: ஏற்கனவே காலியான பகுதிகளைத் தவிர்",
    "Make it ready for the next owner": "அடுத்த உரிமையாளருக்குத் தயார் செய்",
  },
  hi: {
    "Drives & cards": "ड्राइव और कार्ड", "Drives": "ड्राइव", "Phones": "फ़ोन", "Laptop": "लैपटॉप", "Files": "फ़ाइलें",
    "Refresh": "रीफ़्रेश", "History": "इतिहास", "Settings": "सेटिंग्स",
    "Erase it so nothing comes back": "ऐसे मिटाएँ कि कुछ वापस न आए",
    "Erase": "मिटाएँ", "Partitions": "पार्टिशन", "Check": "जाँचें", "What you'll get": "आपको क्या मिलेगा",
    "Method": "तरीका", "Recommended": "सुझाया गया", "Erase drive": "ड्राइव मिटाएँ", "Stop": "रोकें",
    "Save certificate": "प्रमाणपत्र सहेजें", "Back to this drive": "इस ड्राइव पर वापस", "Try again": "फिर से कोशिश करें",
    "Format": "फ़ॉर्मैट", "Verified wipe": "सत्यापित मिटाना", "Best-effort wipe": "भरसक मिटाना",
    "Not clean": "साफ़ नहीं", "Plug in what you want to erase": "जो मिटाना है उसे लगाएँ",
    "No drives found": "कोई ड्राइव नहीं मिली", "No phone connected": "कोई फ़ोन नहीं जुड़ा",
    "Connect the phone you're selling": "जो फ़ोन बेच रहे हैं उसे जोड़ें", "Erase several drives": "कई ड्राइव मिटाएँ",
    "Done choosing": "चुनना हो गया", "Is this drive really empty?": "क्या यह ड्राइव सच में खाली है?",
    "Quick look": "जल्दी देखें", "Full check": "पूरी जाँच", "Looks empty": "खाली लगती है",
    "Not empty": "खाली नहीं", "Mostly blank": "ज़्यादातर खाली", "Erase this drive": "यह ड्राइव मिटाएँ",
    "Do a full check": "पूरी जाँच करें", "Back": "वापस", "Erase files, keep the drive": "ड्राइव रखें, फ़ाइलें मिटाएँ",
    "Clear deleted files": "हटाई गई फ़ाइलों के निशान मिटाएँ", "Shred files or folders": "फ़ाइलें या फ़ोल्डर हमेशा के लिए मिटाएँ",
    "Choose files": "फ़ाइलें चुनें", "Choose a folder": "फ़ोल्डर चुनें", "Shred": "हमेशा के लिए मिटाएँ",
    "Done": "हो गया", "Close": "बंद करें", "Didn't finish": "पूरा नहीं हुआ",
    "Export as spreadsheet (CSV)": "स्प्रेडशीट के रूप में सहेजें (CSV)", "Open folder": "फ़ोल्डर खोलें",
    "Date": "तारीख", "Device": "डिवाइस", "Result": "नतीजा", "Customer / asset": "ग्राहक / एसेट", "Signed": "हस्ताक्षर",
    "Verified": "सत्यापित", "Best-effort": "भरसक", "Confirmed": "पुष्ट", "By this PC": "इस पीसी से",
    "Your shop or company on certificates": "प्रमाणपत्रों पर आपकी दुकान या कंपनी", "Name": "नाम", "Address": "पता",
    "Phone, email or website": "फ़ोन, ईमेल या वेबसाइट", "Usually erased by": "आमतौर पर मिटाने वाले",
    "Choose logo": "लोगो चुनें", "Remove": "हटाएँ", "Save": "सहेजें", "Your signer code": "आपका हस्ताक्षर कोड",
    "Look": "रूप", "Match my computer": "कंप्यूटर जैसा", "Light": "हल्का", "Dark": "गहरा", "Language": "भाषा",
    "Install Nil on this computer": "इस कंप्यूटर पर Nil इंस्टॉल करें", "Install": "इंस्टॉल करें", "Updates": "अपडेट",
    "Help": "मदद", "Make a support report": "सहायता रिपोर्ट बनाएँ", "Privacy": "गोपनीयता",
    "Make a boot pen drive": "बूट पेन ड्राइव बनाएँ", "Nil Boot is ready on this PC": "Nil Boot इस पीसी पर तैयार है",
    "Use a different file": "दूसरी फ़ाइल इस्तेमाल करें", "How Nil knows": "Nil कैसे जानता है",
    "A quarter": "चौथाई", "Half": "आधा", "Three quarters": "तीन-चौथाई", "All of it": "पूरा",
    "Type an exact size": "सटीक आकार लिखें",
    "Add customer or asset details to the certificate (optional)": "प्रमाणपत्र में ग्राहक या एसेट की जानकारी जोड़ें (वैकल्पिक)",
    "Customer": "ग्राहक", "Asset tag or invoice": "एसेट टैग या बिल", "Erased by": "मिटाने वाले",
    "Create partition": "पार्टिशन बनाएँ", "Delete partition": "पार्टिशन हटाएँ", "Delete": "हटाएँ", "Drive letter": "ड्राइव अक्षर",
    "Extend": "बढ़ाएँ", "Shrink": "घटाएँ", "Rename": "नाम बदलें", "File system": "फ़ाइल सिस्टम",
    "Android": "Android", "iPhone": "iPhone", "Afterwards, make it ready to use": "बाद में, इस्तेमाल के लिए तैयार करें",
    "Read back every sector afterwards": "बाद में हर सेक्टर दोबारा पढ़ें",
    "Smart erase: skip parts that are already blank": "स्मार्ट मिटाना: पहले से खाली हिस्से छोड़ें",
    "Make it ready for the next owner": "अगले मालिक के लिए तैयार करें",
  },
};

let LANG = "en";
const ORIG_TEXT = new WeakMap();

function trNode(n) {
  if (n.nodeType === 3) {
    if (!ORIG_TEXT.has(n)) ORIG_TEXT.set(n, n.nodeValue);
    const orig = ORIG_TEXT.get(n), key = orig.trim();
    if (!key) return;
    const t = LANG !== "en" && I18N[LANG][key];
    const want = t ? orig.replace(key, t) : orig;
    if (n.nodeValue !== want) n.nodeValue = want;
    return;
  }
  if (n.nodeType !== 1 || n.tagName === "SCRIPT" || n.tagName === "STYLE") return;
  if (n.hasAttribute && n.hasAttribute("placeholder")) {
    if (!n.dataset.ph) n.dataset.ph = n.getAttribute("placeholder");
    const t = LANG !== "en" && I18N[LANG][n.dataset.ph];
    n.setAttribute("placeholder", t || n.dataset.ph);
  }
  n.childNodes.forEach(trNode);
}

function setLang(l) {
  LANG = I18N[l] ? l : "en";
  document.documentElement.lang = LANG;
  trNode(document.body);
}

new MutationObserver(ms => {
  if (LANG === "en") return;
  for (const m of ms) {
    if (m.type === "characterData") { ORIG_TEXT.delete(m.target); trNode(m.target); }
    else m.addedNodes.forEach(trNode);
  }
}).observe(document.body, { childList: true, subtree: true });
