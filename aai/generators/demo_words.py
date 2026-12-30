"""Words for demo data, in English and Arabic: names, places, lists that people choose from, and sentences. All people and companies are invented.

A table or a field is recognised by its name. What is not here comes from the local model, or in the end from ``UNKNOWN``."""

from __future__ import annotations

import math
import re
from datetime import datetime, timedelta

Pair = tuple[str, str]


def _pairs(text: str) -> list[Pair]:
    out = []
    for line in text.strip().split(";"):
        en, _, ar = line.strip().partition("|")
        out.append((en.strip(), ar.strip()))
    return out


# nationality, men, women, family names
_PEOPLE = [
    ("United Arab Emirates", "Ahmed|أحمد; Khalid|خالد; Saeed|سعيد; Hamdan|حمدان; Rashid|راشد", "Mariam|مريم; Fatima|فاطمة; Noura|نورة", "Al Mansoori|المنصوري; Al Suwaidi|السويدي; Al Ketbi|الكتبي; Al Shamsi|الشامسي; Al Falasi|الفلاسي"),
    ("India", "Rajesh|راجيش; Anil|أنيل; Suresh|سوريش; Vijay|فيجاي; Manoj|مانوج", "Priya|بريا; Anjali|أنجالي; Lakshmi|لاكشمي", "Kumar|كومار; Nair|ناير; Sharma|شارما; Menon|مينون; Patel|باتيل"),
    ("Pakistan", "Imran|عمران; Bilal|بلال; Usman|عثمان; Kashif|كاشف; Tariq|طارق", "Ayesha|عائشة; Sana|سناء; Hina|حنا", "Khan|خان; Malik|مالك; Hussain|حسين; Butt|بوت; Raza|رضا"),
    ("Egypt", "Mahmoud|محمود; Mostafa|مصطفى; Karim|كريم; Hossam|حسام; Youssef|يوسف", "Mona|منى; Heba|هبة; Dina|دينا", "Hassan|حسن; Ibrahim|إبراهيم; Farouk|فاروق; Abdelrahman|عبدالرحمن; Saleh|صالح"),
    ("Philippines", "Jose|خوسيه; Ramon|رامون; Carlo|كارلو; Miguel|ميغيل; Antonio|أنطونيو", "Maria|ماريا; Grace|غريس; Angela|أنجيلا", "Santos|سانتوس; Reyes|رييس; Cruz|كروز; Garcia|غارسيا; Mendoza|ميندوزا"),
    ("Jordan", "Omar|عمر; Laith|ليث; Zaid|زيد; Faris|فارس; Samer|سامر", "Rania|رانيا; Lina|لينا; Dana|دانا", "Haddad|حداد; Nasser|ناصر; Khoury|خوري; Odeh|عودة; Qasem|قاسم"),
    ("Bangladesh", "Rahim|رحيم; Kamal|كمال; Jamal|جمال; Habib|حبيب; Shafiq|شفيق", "Nasrin|نسرين; Salma|سلمى; Rokeya|رقية", "Uddin|الدين; Ahmed|أحمد; Miah|ميا; Rahman|الرحمن; Chowdhury|شودري"),
]


def person(k: int) -> dict[str, str]:
    """The k-th invented person. The first 400 are all different."""
    nation, men, women, families = _PEOPLE[k % len(_PEOPLE)]
    k //= len(_PEOPLE)
    him, her, family = _pairs(men), _pairs(women), _pairs(families)
    woman = k % 4 == 3
    first = (her if woman else him)[(k // 4 if woman else k - k // 4) % len(her if woman else him)]
    last = family[(k + k // 5) % len(family)]
    return {"first": first[0], "first_ar": first[1], "last": last[0], "last_ar": last[1], "en": f"{first[0]} {last[0]}", "ar": f"{first[1]} {last[1]}", "gender": "Female" if woman else "Male", "nation": nation}


COMPANIES = _pairs("""Al Noor Trading LLC|شركة النور للتجارة; Gulf Star Services|نجمة الخليج للخدمات; Desert Line Transport|خط الصحراء للنقل; Emirates Technical Supplies|الإمارات للتوريدات الفنية;
 Blue Marina Contracting|المارينا الزرقاء للمقاولات; Falcon Office Solutions|حلول الصقر المكتبية; Oasis Food Industries|الواحة للصناعات الغذائية; Pearl Medical Equipment|اللؤلؤة للمعدات الطبية;
 Horizon Auto Parts|الأفق لقطع غيار السيارات; Al Safa Engineering|الصفا الهندسية; Palm Logistics|النخلة للخدمات اللوجستية; Al Waha General Trading|الواحة للتجارة العامة;
 Silver Dune Tourism|الكثيب الفضي للسياحة; Creek Electronics|الخور للإلكترونيات; Al Bayan Printing|البيان للطباعة""")

# English, Arabic, code, latitude, longitude, country, emirate
CITIES = [("Dubai", "دبي", "DXB", 25.2048, 55.2708, "United Arab Emirates", "Dubai"), ("Abu Dhabi", "أبوظبي", "AUH", 24.4539, 54.3773, "United Arab Emirates", "Abu Dhabi"),
          ("Sharjah", "الشارقة", "SHJ", 25.3463, 55.4209, "United Arab Emirates", "Sharjah"), ("Al Ain", "العين", "AAN", 24.2075, 55.7447, "United Arab Emirates", "Abu Dhabi"),
          ("Ajman", "عجمان", "AJM", 25.4052, 55.5136, "United Arab Emirates", "Ajman"), ("Ras Al Khaimah", "رأس الخيمة", "RKT", 25.7895, 55.9432, "United Arab Emirates", "Ras Al Khaimah"),
          ("Fujairah", "الفجيرة", "FJR", 25.1288, 56.3265, "United Arab Emirates", "Fujairah"), ("Hatta", "حتا", "HTA", 24.7967, 56.1175, "United Arab Emirates", "Dubai"),
          ("Muscat", "مسقط", "MCT", 23.5880, 58.3829, "Oman", ""), ("Riyadh", "الرياض", "RUH", 24.7136, 46.6753, "Saudi Arabia", ""), ("Doha", "الدوحة", "DOH", 25.2854, 51.5310, "Qatar", "")]
# English, Arabic, city, latitude, longitude, address
AREAS = [("Al Ghubaiba", "الغبيبة", "Dubai", 25.2650, 55.2890, "Al Ghubaiba Road, Bur Dubai"), ("Gold Souq", "سوق الذهب", "Dubai", 25.2867, 55.3003, "Al Khor Street, Deira"), ("Al Quoz", "القوز", "Dubai", 25.1367, 55.2380, "Al Quoz Industrial Area 2"),
         ("Dubai Marina", "دبي مارينا", "Dubai", 25.0805, 55.1403, "Al Marsa Street, Dubai Marina"), ("Abu Dhabi Central", "أبوظبي المركزية", "Abu Dhabi", 24.4670, 54.3720, "Sultan Bin Zayed Street, Al Wahda"), ("Mussafah", "مصفح", "Abu Dhabi", 24.3500, 54.5050, "Mussafah Industrial, M14"),
         ("Yas Island", "جزيرة ياس", "Abu Dhabi", 24.4980, 54.6050, "Yas Drive, Yas Island"), ("Al Jubail", "الجبيل", "Sharjah", 25.3536, 55.3802, "Corniche Street, Al Jubail"), ("University City", "المدينة الجامعية", "Sharjah", 25.2920, 55.4790, "University City Road"),
         ("Al Ain Central", "العين المركزية", "Al Ain", 24.2191, 55.7650, "Zayed Bin Sultan Street, Central District"), ("Al Jimi", "الجيمي", "Al Ain", 24.2430, 55.7370, "Al Jimi Street"), ("Al Musalla", "المصلى", "Ajman", 25.3990, 55.4790, "Sheikh Khalifa Street, Al Musalla"),
         ("Al Nakheel", "النخيل", "Ras Al Khaimah", 25.7930, 55.9660, "Al Muntasir Road, Al Nakheel"), ("Fujairah Corniche", "كورنيش الفجيرة", "Fujairah", 25.1390, 56.3520, "Corniche Road"), ("Hatta Heritage Village", "قرية حتا التراثية", "Hatta", 24.8020, 56.1250, "Hatta Main Road"),
         ("Ruwi", "روي", "Muscat", 23.5950, 58.5450, "Al Jaame Street, Ruwi")]

# The first line that fits the name of the table is used.
LISTS: list[tuple[str, list[Pair]]] = [(k, _pairs(v)) for k, v in [
    (r"nationalit|^countr|_country$", "United Arab Emirates|الإمارات العربية المتحدة; Oman|عُمان; Saudi Arabia|المملكة العربية السعودية; Qatar|قطر; Kuwait|الكويت; Bahrain|البحرين; India|الهند; Pakistan|باكستان; Egypt|مصر; Jordan|الأردن; Philippines|الفلبين; Bangladesh|بنغلاديش"),
    (r"emirate|governorate|province", "Dubai|دبي; Abu Dhabi|أبوظبي; Sharjah|الشارقة; Ajman|عجمان; Umm Al Quwain|أم القيوين; Ras Al Khaimah|رأس الخيمة; Fujairah|الفجيرة"),
    (r"gender|^sex$", "Male|ذكر; Female|أنثى"),
    (r"language", "Arabic|العربية; English|الإنجليزية; Hindi|الهندية; Urdu|الأردية; Filipino|الفلبينية; Bengali|البنغالية"),
    (r"weekday|day_of_week", "Monday|الاثنين; Tuesday|الثلاثاء; Wednesday|الأربعاء; Thursday|الخميس; Friday|الجمعة; Saturday|السبت; Sunday|الأحد"),
    (r"day_(kind|type)", "Working day|يوم عمل; Weekend|عطلة نهاية الأسبوع; Public holiday|عطلة رسمية; Ramadan|رمضان; School holiday|عطلة مدرسية; Special event|فعالية خاصة"),
    (r"day_fallback|fallback", "Same as working day|مثل يوم العمل; Same as weekend|مثل عطلة نهاية الأسبوع; No departures|لا توجد رحلات"),
    (r"marital", "Single|أعزب; Married|متزوج; Divorced|مطلق; Widowed|أرمل"),
    (r"religion", "Islam|الإسلام; Christianity|المسيحية; Hinduism|الهندوسية; Other|أخرى"),
    (r"blood", "A+|A+; A-|A-; B+|B+; B-|B-; AB+|AB+; AB-|AB-; O+|O+; O-|O-"),
    (r"education|qualification_type|degree", "High school|الثانوية العامة; Diploma|دبلوم; Bachelor's degree|بكالوريوس; Master's degree|ماجستير; Doctorate|دكتوراه"),
    (r"employment_(type|kind)|contract_type", "Full time|دوام كامل; Part time|دوام جزئي; Fixed-term contract|عقد محدد المدة; Outsourced|تعهيد; Trainee|متدرب"),
    (r"job|position$|designation|occupation", "Operations manager|مدير العمليات; Supervisor|مشرف; Accountant|محاسب; Coordinator|منسق; Technician|فني; Sales executive|تنفيذي مبيعات; Customer service agent|موظف خدمة عملاء; Driver|سائق"),
    (r"department|division|business_unit", "Operations|العمليات; Human Resources|الموارد البشرية; Finance|المالية; Procurement|المشتريات; Information Technology|تقنية المعلومات; Maintenance|الصيانة; Safety and Quality|السلامة والجودة; Customer Service|خدمة العملاء"),
    (r"^office|_office$|branch", "Head Office|المكتب الرئيسي; Operations Control Centre|مركز التحكم بالعمليات; Abu Dhabi Office|مكتب أبوظبي; Sharjah Office|مكتب الشارقة; Al Ain Office|مكتب العين; Customer Service Office|مكتب خدمة العملاء"),
    (r"workshop|garage", "Central Workshop Al Quoz|الورشة المركزية القوز; Mussafah Workshop|ورشة مصفح; Sharjah Workshop|ورشة الشارقة; Tyre and Brake Centre|مركز الإطارات والفرامل; Body and Paint Workshop|ورشة الهيكل والدهان"),
    (r"warehouse|store$|storage", "Jebel Ali Main Warehouse|مستودع جبل علي الرئيسي; Al Quoz Store|مخزن القوز; Mussafah Warehouse|مستودع مصفح; Sharjah Store|مخزن الشارقة"),
    (r"leave_(type|kind)|absence_type", "Annual leave|إجازة سنوية; Sick leave|إجازة مرضية; Emergency leave|إجازة طارئة; Unpaid leave|إجازة بدون راتب; Hajj leave|إجازة حج; Paternity leave|إجازة أبوة"),
    (r"licen[cs]e_type|licen[cs]e_class", "Light vehicle|مركبة خفيفة; Light bus|حافلة خفيفة; Heavy bus|حافلة ثقيلة; Heavy truck|شاحنة ثقيلة; Motorcycle|دراجة نارية"),
    (r"licen[cs]e_authorit|authorit|issuer", "Dubai Licensing Centre|مركز ترخيص دبي; Abu Dhabi Licensing Centre|مركز ترخيص أبوظبي; Sharjah Licensing Centre|مركز ترخيص الشارقة; Ajman Licensing Centre|مركز ترخيص عجمان"),
    (r"endorsement", "Passenger transport|نقل الركاب; School transport|النقل المدرسي; Articulated vehicle|مركبة مفصلية; Hazardous goods|المواد الخطرة"),
    (r"visa_(type|kind|category)", "Tourist visa 30 days|تأشيرة سياحية 30 يوما; Tourist visa 60 days|تأشيرة سياحية 60 يوما; Transit visa 4 days|تأشيرة عبور 4 أيام; Family visit visa 90 days|تأشيرة زيارة عائلية 90 يوما; Business visa 30 days|تأشيرة أعمال 30 يوما"),
    (r"permit_type|pass_type", "Professional driver permit|تصريح سائق مهني; School transport permit|تصريح النقل المدرسي; Airport area permit|تصريح منطقة المطار; Night work permit|تصريح عمل ليلي"),
    (r"document_(type|kind)", "Passport|جواز السفر; Emirates ID|الهوية الإماراتية; Driving licence|رخصة القيادة; Medical certificate|شهادة طبية; Employment contract|عقد العمل; Vehicle registration|ملكية المركبة; Insurance policy|وثيقة التأمين; Inspection certificate|شهادة الفحص"),
    (r"medical_(entit|cent|provider)|hospital|clinic", "Al Barsha Medical Centre|مركز البرشاء الطبي; City Care Hospital|مستشفى سيتي كير; Mussafah Occupational Clinic|عيادة مصفح للصحة المهنية; Al Qasimia Clinic|عيادة القاسمية"),
    (r"fitness_result|medical_result", "Fit|لائق; Fit with restrictions|لائق مع قيود; Temporarily unfit|غير لائق مؤقتا; Unfit|غير لائق"),
    (r"medical_restriction|health_restriction", "Must wear glasses|يجب ارتداء النظارات; No night driving|لا قيادة ليلية; No heavy lifting|لا رفع أحمال ثقيلة; Hearing aid required|يلزم جهاز سمع"),
    (r"restriction_(kind|type)|limit_kind", "Speed limit|حد السرعة; City routes only|خطوط المدينة فقط; No night operation|لا تشغيل ليلي; Reduced passenger number|عدد ركاب مخفض"),
    (r"^course|training_(course|type)|_course$", "Defensive driving|القيادة الوقائية; First aid|الإسعافات الأولية; Customer service|خدمة العملاء; Fire safety|السلامة من الحريق; Route familiarisation|التعرف على الخط; Electric vehicle handling|التعامل مع المركبات الكهربائية"),
    (r"training_result|exam_result", "Passed|ناجح; Passed with distinction|ناجح بامتياز; Failed|راسب; Not completed|غير مكتمل"),
    (r"inspection_(kind|type)", "Daily walk-around|الفحص اليومي; Monthly technical inspection|الفحص الفني الشهري; Annual registration inspection|فحص التسجيل السنوي; After repair|بعد الإصلاح"),
    (r"inspection_result|check_result|test_result", "Passed|ناجح; Passed with remarks|ناجح مع ملاحظات; Failed|راسب"),
    (r"fuel", "Diesel|ديزل; Compressed natural gas|غاز طبيعي مضغوط; Electric|كهربائي; Hybrid|هجين; Petrol|بنزين"),
    (r"transmission", "Automatic|أوتوماتيكي; Manual|يدوي; Automated manual|يدوي آلي; Single speed (electric)|سرعة واحدة (كهربائي)"),
    (r"manufacturer|^brand|_brand$|vehicle_make|^make$", "Gulf Coach|غلف كوتش; Nordbus|نوردباص; Atlas Motors|أطلس موتورز; Orient Vehicles|أورينت للمركبات; Eurocity|يوروسيتي"),
    (r"(bus|vehicle|car|fleet)_(category|class)", "City bus|حافلة مدينة; Intercity coach|حافلة بين المدن; Minibus|حافلة صغيرة; Double-decker|حافلة ذات طابقين; Articulated bus|حافلة مفصلية"),
    (r"equipment", "Fire extinguisher|طفاية حريق; First aid kit|حقيبة إسعافات أولية; Emergency hammer|مطرقة طوارئ; Warning triangle|مثلث تحذير; Reflective vest|سترة عاكسة; Wheelchair ramp|منحدر كرسي متحرك"),
    (r"defect_(area|kind|type)|component", "Brakes|الفرامل; Engine|المحرك; Doors|الأبواب; Air conditioning|التكييف; Tyres and wheels|الإطارات والعجلات; Lights and electrics|الإضاءة والكهرباء; Steering|التوجيه; Seats and interior|المقاعد والداخلية"),
    (r"maintenance_(kind|type)|work_kind|service_kind", "Preventive service|صيانة وقائية; Brake service|صيانة الفرامل; Engine repair|إصلاح المحرك; Air-conditioning service|صيانة التكييف; Tyre replacement|استبدال الإطارات; Body repair|إصلاح الهيكل"),
    (r"stop_cause|breakdown|downtime", "Technical breakdown|عطل فني; Accident damage|ضرر حادث; Failed inspection|عدم اجتياز الفحص; Waiting for spare parts|انتظار قطع الغيار; Cleaning after incident|تنظيف بعد حادث"),
    (r"stop_purpose", "Passengers|ركاب; Driver change|تبديل السائق; Break|استراحة; Refuelling|تزود بالوقود; Technical stop|توقف فني"),
    (r"break_(kind|type)", "Meal break|استراحة طعام; Prayer break|استراحة صلاة; Rest break|استراحة راحة; Refuelling break|استراحة تزود بالوقود"),
    (r"duty_(type|kind)|shift", "Morning shift|المناوبة الصباحية; Evening shift|المناوبة المسائية; Night shift|المناوبة الليلية; Split shift|مناوبة مقسمة; Standby|احتياط"),
    (r"eligibility_reason|ineligib", "Licence expired|انتهت الرخصة; Medical certificate expired|انتهت الشهادة الطبية; Rest time too short|وقت الراحة قصير جدا; Not qualified for the vehicle type|غير مؤهل لنوع المركبة; On approved leave|في إجازة معتمدة; Already assigned|مكلف بالفعل"),
    (r"trip_category|journey_type", "Scheduled intercity|رحلة مجدولة بين المدن; Express|سريعة; Extra trip|رحلة إضافية; Charter|رحلة مستأجرة; Staff transport|نقل الموظفين"),
    (r"trip_part|_part$", "Schedule|الجدول; Route and stops|المسار والمحطات; Driver|السائق; Bus|الحافلة; Passengers|الركاب"),
    (r"station_service|amenit|facilit", "Waiting hall|صالة انتظار; Ticket office|مكتب التذاكر; Prayer room|مصلى; Toilets|دورات مياه; Cafeteria|كافتيريا; Parking|مواقف سيارات; Wheelchair access|وصول للكراسي المتحركة"),
    (r"service_type|class_of_service", "Standard|عادية; Premium|مميزة; Non-stop|بدون توقف; Night service|خدمة ليلية"),
    (r"priorit|urgency", "Low|منخفضة; Normal|عادية; High|مرتفعة; Urgent|عاجلة"),
    (r"severit|impact|risk_level", "Low|منخفضة; Medium|متوسطة; High|عالية; Critical|حرجة"),
    (r"incident_(type|kind)", "Minor accident|حادث بسيط; Vehicle breakdown|عطل المركبة; Passenger injury|إصابة راكب; Passenger complaint|شكوى راكب; Delay|تأخير"),
    (r"finding_(type|kind)", "Time overlap|تداخل في الوقت; Missing document|وثيقة ناقصة; Expired document|وثيقة منتهية; Rest time too short|وقت الراحة قصير جدا; Data incomplete|بيانات غير مكتملة"),
    (r"feedback_(kind|type)|complaint_type", "Praise|إشادة; Complaint|شكوى; Suggestion|اقتراح; Safety remark|ملاحظة سلامة"),
    (r"performance_criteri|criterion|kpi", "Punctuality|الالتزام بالمواعيد; Safe driving|القيادة الآمنة; Customer feedback|آراء العملاء; Fuel efficiency|كفاءة الوقود; Attendance|الحضور"),
    (r"decision", "Accepted|مقبول; Accepted with changes|مقبول مع تعديلات; Declined|مرفوض; Postponed|مؤجل"),
    (r"data_kind|record_kind", "Personal data|بيانات شخصية; Medical data|بيانات طبية; Operational records|سجلات التشغيل; Position data|بيانات المواقع; Audit records|سجلات التدقيق"),
    (r"reject.*reason|reason.*reject", "Incomplete documents|وثائق غير مكتملة; Wrong information|معلومات خاطئة; Not within budget|خارج الميزانية; Duplicate request|طلب مكرر"),
    (r"reason|cause", "Vehicle breakdown|عطل المركبة; Driver illness|مرض السائق; Heavy traffic|ازدحام مروري; Bad weather|طقس سيئ; Road closure|إغلاق الطريق; Low demand|طلب منخفض; High demand|طلب مرتفع; Planned maintenance|صيانة مخططة"),
    (r"(driver|employee|staff|person)_status", "Active|نشط; On leave|في إجازة; Suspended|موقوف; Left|غادر"),
    (r"status|state$", "Open|مفتوح; In progress|قيد التنفيذ; Completed|مكتمل; On hold|معلق; Cancelled|ملغى"),
    (r"currenc", "UAE dirham|درهم إماراتي; US dollar|دولار أمريكي; Euro|يورو; Saudi riyal|ريال سعودي; Omani rial|ريال عماني"),
    (r"payment_(method|type)|pay_method", "Bank transfer|تحويل بنكي; Credit card|بطاقة ائتمان; Cash|نقدا; Cheque|شيك"),
    (r"payment_term", "Immediately|فورا; 15 days|15 يوما; 30 days|30 يوما; 60 days|60 يوما"),
    (r"^bank|_bank$", "Gulf National Bank|بنك الخليج الوطني; Emirates Trade Bank|بنك الإمارات التجاري; Oasis Islamic Bank|بنك الواحة الإسلامي"),
    (r"unit_of|^uom|measure_unit|^unit$", "Piece|قطعة; Box|صندوق; Kilogram|كيلوغرام; Litre|لتر; Metre|متر; Set|طقم; Hour|ساعة"),
    (r"(product|item|stock|material)_(category|type|group)|^categor", "Office supplies|مستلزمات مكتبية; Computers|أجهزة حاسوب; Furniture|أثاث; Spare parts|قطع غيار; Cleaning materials|مواد تنظيف; Safety equipment|معدات سلامة"),
    (r"expense|cost_(type|category|cent)", "Travel|سفر; Fuel|وقود; Accommodation|إقامة; Training|تدريب; Office supplies|مستلزمات مكتبية; Maintenance|صيانة"),
    (r"asset_(type|category)", "Vehicle|مركبة; Computer|حاسوب; Furniture|أثاث; Machine|آلة; Building|مبنى"),
    (r"(customer|client|account)_(type|segment|category|group)", "Individual|فرد; Small business|شركة صغيرة; Corporate|شركة كبيرة; Government|جهة حكومية"),
    (r"lead_source|source$|channel", "Website|الموقع الإلكتروني; Telephone|الهاتف; Referral|توصية; Exhibition|معرض; Social media|وسائل التواصل"),
    (r"industry|sector", "Construction|البناء; Tourism|السياحة; Health care|الرعاية الصحية; Retail|تجارة التجزئة; Education|التعليم; Logistics|الخدمات اللوجستية"),
    (r"special(ty|ity|isation|ization)", "General medicine|الطب العام; Paediatrics|طب الأطفال; Cardiology|أمراض القلب; Orthopaedics|جراحة العظام; Dentistry|طب الأسنان; Dermatology|الأمراض الجلدية"),
    (r"room_type", "Standard room|غرفة عادية; Deluxe room|غرفة ديلوكس; Suite|جناح; Family room|غرفة عائلية"),
    (r"tax", "Standard rate 5 %|النسبة الأساسية 5 %; Zero rate|نسبة صفر; Exempt|معفى"),
    (r"^(product|item|material|spare_part|part|article)s?$", "Laptop computer 14 inch|حاسوب محمول 14 بوصة; Office chair|كرسي مكتب; Printer paper A4|ورق طباعة A4; Brake pad set|طقم فحمات فرامل; Engine oil 20 l|زيت محرك 20 لتر; Air filter|مرشح هواء; LED monitor 27 inch|شاشة 27 بوصة; First aid kit|حقيبة إسعافات أولية; Meeting table|طاولة اجتماعات; Safety helmet|خوذة سلامة"),
    (r"calendar_(entry|holiday)|holiday", "New Year's Day|رأس السنة الميلادية; Eid Al Fitr|عيد الفطر; Arafat Day|يوم عرفة; Eid Al Adha|عيد الأضحى; Islamic New Year|رأس السنة الهجرية; National Day|اليوم الوطني"),
    (r"event", "City marathon|ماراثون المدينة; International book fair|معرض الكتاب الدولي; Food festival|مهرجان الطعام; Football final|نهائي كرة القدم; Technology exhibition|معرض التقنية; Music night at the park|ليلة موسيقية في الحديقة"),
    (r"project", "Head office renovation|تجديد المكتب الرئيسي; New customer portal|بوابة العملاء الجديدة; Warehouse extension|توسعة المستودع; Fleet renewal|تجديد الأسطول; Paperless office|مكتب بلا ورق; Staff training programme|برنامج تدريب الموظفين"),
]]
# Kinds of tables that no line above knows, when there is no model to ask.
UNKNOWN = [(re.compile(k), _pairs(v)) for k, v in [
    (r"type|kind|category|class|group", "Standard|قياسي; Special|خاص; Temporary|مؤقت; Internal|داخلي; External|خارجي"), (r"level|grade", "Basic|أساسي; Intermediate|متوسط; Advanced|متقدم; Expert|خبير"),
    (r"result|outcome", "Passed|ناجح; Passed with remarks|ناجح مع ملاحظات; Failed|راسب")]]

# Vehicle types: English, Arabic, code, seats, standing, first registered licence, least experience in months
VEHICLES = [("City bus 12 m", "حافلة مدينة 12 م", "CITY12", 34, 40, 12), ("Intercity coach", "حافلة بين المدن", "COACH", 49, 0, 24), ("Minibus", "حافلة صغيرة", "MINI", 22, 0, 6), ("Double-decker", "حافلة ذات طابقين", "DD", 78, 20, 36), ("Articulated bus 18 m", "حافلة مفصلية 18 م", "ART18", 46, 70, 36)]
MODELS = _pairs("C12 City|سي 12 سيتي; T49 Touring|تي 49 تورينغ; M22 Compact|إم 22 كومباكت; D78 Panorama|دي 78 بانوراما; A18 Metro|إيه 18 مترو; E12 Electric|إي 12 إلكتريك; T53 Express|تي 53 إكسبرس")

# Sentences by "table.field". The first line that fits is used.
TEXTS: list[tuple[str, list[Pair]]] = [(k, _pairs(v)) for k, v in [
    (r"(leave|absence).*\.(note|remark|reason)", "Family visit|زيارة عائلية; Annual holiday, handover is done|إجازة سنوية وتم التسليم; Personal matter|ظرف شخصي"),
    (r"\.(remarks?|notes?|comment)$", "Checked and complete.|تم التحقق وهو مكتمل.; No special remarks.|لا توجد ملاحظات خاصة.; Agreed with the supervisor.|تم الاتفاق مع المشرف.; To be followed up next week.|تتم المتابعة الأسبوع القادم."),
    (r"\.break", "The breaks were taken as planned.|تم أخذ الاستراحات كما هو مخطط.; The break started ten minutes late.|بدأت الاستراحة متأخرة عشر دقائق."),
    (r"\.(bus|vehicle|car)_", "The vehicle was clean and worked without problems.|كانت المركبة نظيفة وعملت دون مشاكل.; Air conditioning was weak in the last rows.|كان التكييف ضعيفا في الصفوف الأخيرة."),
    (r"\.delay", "No unexpected delays.|لا تأخيرات غير متوقعة.; Ten minutes because of road works.|عشر دقائق بسبب أعمال الطريق."),
    (r"\.difficult", "No difficulties.|لا صعوبات.; Difficult parking at the second stop.|صعوبة الوقوف في المحطة الثانية."),
    (r"\.improve", "A longer stop in the evening would help.|توقف أطول في المساء سيساعد.; The sign at the platform should be larger.|يجب أن تكون اللافتة على الرصيف أكبر."),
    (r"\.passenger", "Friendly passengers, all seats were used.|ركاب ودودون وكل المقاعد مستخدمة.; Two passengers needed help with luggage.|احتاج راكبان إلى مساعدة في الأمتعة."),
    (r"\.(road|traffic)", "Light traffic, dry road.|حركة خفيفة وطريق جاف.; Heavy traffic near the city centre.|ازدحام قرب وسط المدينة."),
    (r"\.station", "The stations were open and clean.|كانت المحطات مفتوحة ونظيفة.; The waiting area was crowded in the evening.|كانت منطقة الانتظار مزدحمة مساء."),
    (r"\.distance", "Longer way because of a closed road.|طريق أطول بسبب إغلاق طريق."),
    (r"incident.*\.(result|outcome)", "Solved on site, and the work continued.|تم الحل في الموقع واستمر العمل.; The damage was repaired on the next day.|تم إصلاح الضرر في اليوم التالي."),
    (r"(^|_)event\.(description|text)", "Departure on time.|المغادرة في الموعد.; All passengers are on board.|جميع الركاب على متن المركبة.; Arrived at the stop as planned.|الوصول إلى المحطة كما هو مخطط.; Short wait because of traffic.|انتظار قصير بسبب الازدحام."),
    (r"work_done", "Replaced the worn parts and tested the function.|تم استبدال الأجزاء البالية واختبار الوظيفة.; Cleaned, adjusted and greased.|تم التنظيف والضبط والتشحيم.; Changed oil and filters.|تم تغيير الزيت والمرشحات."),
    (r"(trip|journey|route|departure).*purpose", "Regular service|خدمة منتظمة; Extra capacity for a public event|سعة إضافية لفعالية عامة; Connection to the airport|ربط مع المطار; Extra departure at the weekend|مغادرة إضافية في عطلة نهاية الأسبوع"),
    (r"question", "Was the information before departure clear?|هل كانت المعلومات قبل المغادرة واضحة؟; Was the vehicle clean and in good condition?|هل كانت المركبة نظيفة وبحالة جيدة؟; Was the planned time enough?|هل كان الوقت المخطط كافيا؟; What should be improved?|ما الذي يجب تحسينه؟"),
    (r"answer", "Thank you. The point was discussed and corrected.|شكرا. تمت مناقشة النقطة وتصحيحها.; We checked it, and no further action is needed.|تحققنا من الأمر ولا يلزم أي إجراء آخر.; The plan was changed for next week.|تم تغيير الخطة للأسبوع القادم."),
    (r"defect|fault|damage", "Rear door closes slowly.|الباب الخلفي يغلق ببطء.; Air conditioning is weak in the last rows.|التكييف ضعيف في الصفوف الأخيرة.; Unusual noise from the front brakes.|صوت غير معتاد من الفرامل الأمامية.; Left indicator does not work.|إشارة الانعطاف اليسرى لا تعمل."),
    (r"work_order|maintenance|repair", "Replace the front brake pads and test the brakes.|استبدال فحمات الفرامل الأمامية واختبار الفرامل.; Service at the planned mileage: oil, filters and belts.|صيانة عند المسافة المخططة: الزيت والمرشحات والسيور.; Check the cooling system and refill the coolant.|فحص نظام التبريد وإعادة تعبئة سائل التبريد.; Repair the door motor and adjust the sensor.|إصلاح محرك الباب وضبط الحساس."),
    (r"measure", "Informed the control centre and took care of the passengers.|تم إبلاغ مركز التحكم والاهتمام بالركاب.; Replacement vehicle was sent.|تم إرسال مركبة بديلة.; Photos were taken and the report was written.|تم التقاط الصور وكتابة التقرير."),
    (r"incident", "Light contact with a parked car while leaving the stop. Nobody was hurt.|احتكاك بسيط بسيارة متوقفة أثناء مغادرة الموقف. لم يصب أحد.; A passenger felt unwell and got help from the staff.|شعر راكب بتوعك وحصل على مساعدة من الموظفين.; The vehicle stopped because of a warning light.|توقفت المركبة بسبب ضوء تحذير."),
    (r"lost|found_item", "Black backpack|حقيبة ظهر سوداء; Mobile phone with blue cover|هاتف محمول بغطاء أزرق; Children's jacket|سترة أطفال; Umbrella|مظلة"),
    (r"feedback|comment|review", "Everything went as planned, and the passengers were satisfied.|سار كل شيء كما هو مخطط وكان الركاب راضين.; Some delay because of traffic, otherwise no problem.|بعض التأخير بسبب الازدحام، وغير ذلك لا مشكلة.; Friendly service and clean vehicle.|خدمة ودودة ومركبة نظيفة.; The waiting area was crowded in the evening.|كانت منطقة الانتظار مزدحمة مساء."),
    (r"investigat", "The times in the plan and in the record are different.|تختلف الأوقات بين الخطة والسجل.; The delay came from road works that were not announced.|نتج التأخير عن أعمال طرق لم يعلن عنها.; The rules were followed. Better signs are recommended.|تم اتباع القواعد. يوصى بلافتات أفضل."),
    (r"finding", "The planned time overlaps with another plan by ten minutes.|يتداخل الوقت المخطط مع خطة أخرى بعشر دقائق.; One document ends within thirty days.|تنتهي إحدى الوثائق خلال ثلاثين يوما.; All required data is complete.|جميع البيانات المطلوبة مكتملة."),
    (r"legal|law|source", "Retention rule of the company, section 4|قاعدة الاحتفاظ في الشركة، القسم 4; Labour records rule, article 12|قاعدة سجلات العمل، المادة 12; Data protection policy, section 7|سياسة حماية البيانات، القسم 7"),
    (r"activity", "Replaced the worn parts and tested the function.|تم استبدال الأجزاء البالية واختبار الوظيفة.; Cleaned, adjusted and greased.|تم التنظيف والضبط والتشحيم.; Changed oil and filters.|تم تغيير الزيت والمرشحات."),
    (r"purpose|objective", "Regular service|خدمة منتظمة; Extra capacity for a public event|سعة إضافية لفعالية عامة; Business visit|زيارة عمل; Monthly need of the department|الاحتياج الشهري للقسم"),
    (r"justif|reason", "Needed for the daily work of the team.|مطلوب للعمل اليومي للفريق.; Replaces equipment that is no longer reliable.|يحل محل معدات لم تعد موثوقة.; Family matter|ظرف عائلي"),
    (r"purchase|request|order", "Please deliver to the main reception.|يرجى التسليم إلى الاستقبال الرئيسي.; Needed before the end of the month.|مطلوب قبل نهاية الشهر.; Standard order of the department.|طلب اعتيادي للقسم."),
    (r"ui_text|help_text", "Save|حفظ; Cancel|إلغاء; The record was saved.|تم حفظ السجل.; Please choose a value from the list.|يرجى اختيار قيمة من القائمة."),
    (r"", "Checked and complete.|تم التحقق وهو مكتمل.; No special remarks.|لا توجد ملاحظات خاصة.; Agreed with the supervisor.|تم الاتفاق مع المشرف.; To be followed up next week.|تتم المتابعة الأسبوع القادم."),
]]
SUBJECTS = _pairs("Monthly office supplies|المستلزمات المكتبية الشهرية; New laptops for the team|حواسيب محمولة جديدة للفريق; Meeting room equipment|معدات غرفة الاجتماعات; Safety equipment for the workshop|معدات السلامة للورشة; Customer visit preparation|التحضير لزيارة العميل; Quarterly service review|مراجعة الخدمة الفصلية; Update of the operating plan|تحديث خطة التشغيل; Air-conditioning maintenance|صيانة التكييف")

CASES = _pairs("Repeated delays on the morning departures|تأخيرات متكررة في المغادرات الصباحية; Missing papers in a personnel file|أوراق ناقصة في ملف موظف; Different figures in two records|أرقام مختلفة في سجلين; Complaint about a long waiting time|شكوى من وقت انتظار طويل; Damage found after the night shift|ضرر اكتشف بعد المناوبة الليلية; Late sign-in at the workplace|تسجيل دخول متأخر في مكان العمل; Equipment not returned|معدات لم تتم إعادتها; Safety remark of a customer|ملاحظة سلامة من عميل")
# What is bought under each subject of the list SUBJECTS, with a price.
GOODS = [[("Printer paper A4, box", "ورق طباعة A4، صندوق", 95), ("Pens blue, 50 pieces", "أقلام زرقاء، 50 قطعة", 40), ("Toner black", "حبر أسود", 260), ("Folders, 25 pieces", "ملفات، 25 قطعة", 55)],
         [("Laptop computer 14 inch", "حاسوب محمول 14 بوصة", 3450), ("Docking station", "قاعدة توصيل", 520), ("Laptop bag", "حقيبة حاسوب", 110)],
         [("Projector", "جهاز عرض", 2800), ("Conference telephone", "هاتف مؤتمرات", 950), ("Whiteboard", "سبورة بيضاء", 340)],
         [("Safety helmet", "خوذة سلامة", 45), ("Safety gloves, 10 pairs", "قفازات سلامة، 10 أزواج", 85), ("Fire extinguisher 6 kg", "طفاية حريق 6 كغ", 180)],
         [("Lunch for 10 guests", "غداء لعشرة ضيوف", 650), ("Airport transfer", "نقل من المطار", 220), ("Welcome gifts", "هدايا ترحيب", 60)],
         [("Consulting day", "يوم استشارة", 1800), ("Printed report", "تقرير مطبوع", 75)],
         [("Planning workshop, one day", "ورشة تخطيط ليوم واحد", 2400), ("Wall calendar", "تقويم حائط", 35)],
         [("Air filter", "مرشح هواء", 70), ("Refrigerant 10 kg", "غاز تبريد 10 كغ", 420), ("Service hour", "ساعة خدمة", 150)]]
PRICES = {name: price for goods in GOODS for en, ar, price in goods for name in (en, ar)}
SPARE_PARTS = _pairs("Brake pad set|طقم فحمات فرامل; Oil filter|مرشح زيت; Engine oil 20 l|زيت محرك 20 لتر; Door sensor|حساس باب; Coolant 10 l|سائل تبريد 10 لتر; Tyre 295/80 R22.5|إطار 295/80 R22.5; Drive belt|سير المحرك; Headlight bulb|مصباح أمامي")
KINDS = {"station": "محطة", "depot": "مستودع", "branch": "فرع", "terminal": "محطة", "warehouse": "مستودع", "site": "موقع", "office": "مكتب"}
# The holidays of the list above: a fixed day of the year, or a day of 2027 by the moon, which comes 354.367 days later each time.
HOLIDAYS = [((1, 1), 1), ("2027-03-09", 3), ("2027-05-15", 1), ("2027-05-16", 3), ("2027-06-06", 1), ((12, 2), 2)]


def holiday(k: int, now: datetime) -> tuple[datetime, int]:
    """The next time of the k-th holiday and how many days it lasts. Days by the moon can differ by one day."""
    when, days = HOLIDAYS[k % len(HOLIDAYS)]
    if isinstance(when, tuple):
        day = datetime(now.year, *when)
        return (day if day >= now else datetime(now.year + 1, *when)), days
    day = datetime.fromisoformat(when)
    turns = math.ceil((now - day).days / 354.367)
    return day + timedelta(days=round(turns * 354.367)), days


def near(place: tuple) -> tuple:
    """The city of ``CITIES`` next to a place."""
    return min(CITIES, key=lambda c: (c[3] - place[2]) ** 2 + (c[4] - place[3]) ** 2)


_COMPILED = [(re.compile(k), v) for k, v in LISTS]
_TEXTS = [(re.compile(k), v) for k, v in TEXTS]


def choices(table: str) -> list[Pair] | None:
    """The entries of a list that people choose from, by the name of the table."""
    return next((v for k, v in _COMPILED if k.search(table)), None)


def unknown(table: str, label: str) -> list[Pair]:
    return next((v for k, v in UNKNOWN if k.search(table)), None) or [(f"{label} {x}", f"{label} {x}") for x in ("A", "B", "C", "D")]


def sentences(table: str, field: str) -> list[Pair]:
    return next(v for k, v in _TEXTS if k.search(f"{table}.{field}"))
