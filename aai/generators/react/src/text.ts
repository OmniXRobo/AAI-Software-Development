import { createContext, useContext } from 'react'
import type { Refusal } from './api'
import type { Entity, Field, Labels, Language, Meta, Value } from './types'

// Each line: English, Arabic.
const TEXTS = {
  home: ['Home', 'الرئيسية'], sign_in: ['Sign in', 'تسجيل الدخول'], sign_out: ['Sign out', 'تسجيل الخروج'], username: ['User name', 'اسم المستخدم'], password: ['Password', 'كلمة المرور'],
  menu: ['Menu', 'القائمة'], all_pages: ['All pages', 'كل الصفحات'],
  admin_only: ['This account manages people and settings only. The other pages belong to roles. Under People and units, add a person and choose the roles, then sign in as that person.', 'هذا الحساب يدير المستخدمين والإعدادات فقط. الصفحات الأخرى مرتبطة بالأدوار. أضف شخصًا واختر أدواره في «المستخدمون والوحدات»، ثم سجّل الدخول باسمه.'],
  skip: ['Skip to the content', 'انتقل إلى المحتوى'], account: ['My account', 'حسابي'], people: ['People and units', 'المستخدمون والوحدات'], audit_all: ['Activity log', 'سجل النشاط'],
  reports: ['Reports', 'التقارير'], administration: ['Administration', 'الإدارة'], messages: ['Messages', 'الرسائل'], no_messages: ['No messages.', 'لا توجد رسائل.'], seen: ['Mark all as read', 'تحديد الكل كمقروء'],
  loading: ['Loading…', 'جارٍ التحميل…'], again: ['Try again', 'أعد المحاولة'], back: ['Back', 'رجوع'], close: ['Close', 'إغلاق'], cancel: ['Cancel', 'إلغاء'], save: ['Save', 'حفظ'], saved: ['Saved.', 'تم الحفظ.'],
  add: ['New', 'جديد'], edit: ['Edit', 'تعديل'], remove: ['Delete', 'حذف'], remove_sure: ['Delete this record? This cannot be undone.', 'هل تريد حذف هذا السجل؟ لا يمكن التراجع عن ذلك.'],
  more_filters: ['{n} more filters', '{n} عوامل تصفية أخرى'], fewer_filters: ['Fewer filters', 'عوامل تصفية أقل'], search: ['Search', 'بحث'], filter: ['Filter', 'تصفية'], add_filter: ['Add a condition', 'إضافة شرط'], clear: ['Clear', 'مسح'], columns: ['Columns', 'الأعمدة'], export: ['Export', 'تصدير'], import: ['Import', 'استيراد'],
  views: ['Saved views', 'العروض المحفوظة'], view_name: ['Name of the view', 'اسم العرض'], save_view: ['Save this view', 'حفظ هذا العرض'], print: ['Print', 'طباعة'],
  alerts: ['Alerts', 'التنبيهات'], dashboards: ['Dashboards', 'لوحات المعلومات'], from: ['From', 'من'], to_day: ['To', 'إلى'], calendar: ['Availability', 'التوفر'], available: ['Available for this period.', 'متاح في هذه الفترة.'], not_available: ['Not available for this period:', 'غير متاح في هذه الفترة:'], check_period: ['Check', 'تحقق'], free_day: ['Free', 'متاح'], at_moment: ['At this time', 'في هذا الوقت'], days: ['Days', 'الأيام'], whose_days: ['Person', 'الشخص'], days_allowed: ['Allowed', 'المسموح'], days_open: ['Left', 'المتبقي'], address: ['Details', 'التفاصيل'], refused_only: ['Refused attempts only', 'المحاولات المرفوضة فقط'], everything: ['All', 'الكل'], not_followed: ['Not filtered by {n}', 'غير مصفّى حسب {n}'], share: ['Share', 'النسبة'], records_of: ['Report: {n}', 'التقرير: {n}'],
  nothing: ['Nothing here yet.', 'لا يوجد شيء بعد.'], nothing_found: ['Nothing fits these conditions.', 'لا يوجد ما يطابق هذه الشروط.'], total: ['{n} in total', 'المجموع {n}'],
  page: ['Page {n} of {m}', 'الصفحة {n} من {m}'], previous: ['Previous', 'السابق'], next: ['Next', 'التالي'], page_size: ['Rows on a page', 'الصفوف في الصفحة'],
  number: ['Number', 'الرقم'], state: ['State', 'الحالة'], changed: ['Changed', 'آخر تعديل'], yes: ['Yes', 'نعم'], no: ['No', 'لا'], choose: ['Choose…', 'اختر…'], none: ['None', 'بدون'], step: ['Step {n} of {m}', 'الخطوة {n} من {m}'], field: ['Field', 'الحقل'],
  condition: ['Condition', 'الشرط'], value: ['Value', 'القيمة'], first_choose: ['First choose: {n}', 'اختر أولاً: {n}'], type_search: ['Type to search', 'اكتب للبحث'], emptied: ['Emptied because it depends on the value you changed: {n}', 'تم المسح لأنه يعتمد على القيمة التي غيّرتها: {n}'],
  worked_out: ['Worked out by the application', 'يُحسب تلقائياً'], history: ['History', 'السجل'], changes: ['Changes', 'التغييرات'], files: ['Files', 'الملفات'], add_file: ['Add a file', 'إضافة ملف'], version: ['Version {n}', 'الإصدار {n}'],
  file_help: ['PDF, pictures, Word, Excel, CSV or text, at most 10 MB. The same name makes a new version.', 'ملف PDF أو صورة أو Word أو Excel أو CSV أو نص، 10 ميغابايت كحد أقصى. الاسم نفسه ينشئ إصداراً جديداً.'],
  waits: ['Waits for approval: {n}', 'بانتظار الموافقة: {n}'], waits_escalated: ['Overdue; it was passed on', 'متأخر؛ تم تصعيده'], approve: ['Approve', 'موافقة'], reject: ['Reject', 'رفض'], delegate: ['Pass to another person', 'تفويض شخص آخر'],
  defects: ['Defects', 'الأعطال'], no_defects: ['No defects here.', 'لا توجد أعطال هنا.'], severity: ['Severity', 'الخطورة'], times: ['{n} times', '{n} مرات'], last_seen: ['last on {n}', 'آخر مرة {n}'],
  assistant: ['Assistant', 'المساعد'], assistant_note: ['It prepares, explains and answers. It never decides.', 'يُحضّر ويوضح ويجيب، ولا يتخذ أي قرار.'], assistant_start: ['Write in your own words, or start with an example:', 'اكتب بكلماتك، أو ابدأ بمثال:'],
  assistant_ask: ['Write to the assistant', 'اكتب إلى المساعد'], assistant_works: ['The assistant is working …', 'المساعد يعمل …'], assistant_actions: ['Actions of the assistant', 'إجراءات المساعد'],
  assistant_missing: ['The language model is not available. I understood only fixed words. You can go on here or use the form.', 'نموذج اللغة غير متاح. فهمت الكلمات المعروفة فقط. يمكنك المتابعة هنا أو استخدام النموذج.'],
  assistant_saved: ['Saved: {n}. Nothing is submitted yet.', 'تم الحفظ: {n}. لم يُقدَّم شيء بعد.'], assistant_only: ['only choice', 'الخيار الوحيد'], assistant_assumed: ['assumed', 'مفترض'], assistant_offered: ['suggested', 'مقترح'],
  open_form: ['Open the form with these values', 'فتح النموذج بهذه القيم'], open_record: ['Open the record', 'فتح السجل'], open_list: ['Open the list: {n}', 'فتح القائمة: {n}'], result: ['Result', 'النتيجة'], request: ['Request', 'الطلب'], model: ['Model', 'النموذج'],
  until_day: ['Until', 'حتى'], all_results: ['All results', 'كل النتائج'], result_PROPOSED: ['Proposed, not confirmed', 'مقترح دون تأكيد'], result_SUBMITTED: ['Confirmed and submitted', 'مؤكد ومُرسل'], result_CONFIRMED: ['Confirmed', 'مؤكد'], result_REFUSED: ['Refused', 'مرفوض'], result_ANSWERED: ['Answered', 'تمت الإجابة'],
  guide: ['Watch it fill in the form', 'شاهد المساعد يملأ النموذج'], guide_now: ['The assistant fills in: {n} ({m} of {k})', 'المساعد يملأ: {n} ({m} من {k})'], stop: ['Stop', 'إيقاف'],
  guide_done: ['The assistant has filled in {n} fields. Check them, then save.', 'ملأ المساعد {n} من الحقول. راجعها ثم احفظ.'], guide_stopped: ['Stopped after {n} of {m} fields. Nothing was saved.', 'توقف بعد {n} من {m} من الحقول. لم يُحفظ شيء.'],
  result_FILLED: ['Form filled in', 'تم ملء النموذج'], result_STOPPED: ['Stopped by the person', 'أوقفه المستخدم'],
  result_ASKED: ['Asked back', 'سؤال من المساعد'], result_UNAVAILABLE: ['Model not available', 'النموذج غير متاح'],
  solved_in: ['solved in {n} by {m}', 'تم الحل في {n} بواسطة {m}'], defect_open: ['All open', 'كل المفتوحة'], defect_new: ['New', 'جديد'], defect_in_work: ['In work', 'قيد العمل'], defect_solved: ['Solved', 'تم الحل'],
  defect_confirmed: ['Confirmed', 'مؤكد'], severity_critical: ['Critical', 'حرج'], severity_high: ['High', 'مرتفع'], severity_medium: ['Medium', 'متوسط'], severity_low: ['Low', 'منخفض'],
  needs_version: ['Name the version with the correction.', 'اذكر الإصدار الذي يحتوي على التصحيح.'], tell_problem: ['Report a problem', 'الإبلاغ عن مشكلة'], problem: ['What happened?', 'ماذا حدث؟'],
  problem_help: ['Do not write passwords, codes or personal data.', 'لا تكتب كلمات مرور أو رموزاً أو بيانات شخصية.'], problem_told: ['Thank you. The number is {n}.', 'شكراً. الرقم هو {n}.'],
  send: ['Send', 'إرسال'], copy: ['Copy', 'نسخ'], copied: ['Copied', 'تم النسخ'], copy_note: ['All other times move along with this one.', 'تتحرك جميع الأوقات الأخرى مع هذا الوقت.'], open_copy: ['Open the copy', 'فتح النسخة'],
  left_out: ['The copy is there. This could not come along:', 'تم إنشاء النسخة. تعذر نسخ ما يلي:'],
  withdraw: ['Withdraw', 'سحب'], reverse: ['Reverse', 'عكس القيد'], reverses: ['This reverses record {n}.', 'هذا السجل يعكس السجل {n}.'], comment: ['Comment', 'تعليق'], person_short: ['Person', 'مستخدم'], person: ['User name of the person', 'اسم مستخدم الشخص'], confirm: ['Confirm', 'تأكيد'],
  start: ['Created', 'أُنشئ'], create: ['Created', 'أُنشئ'], update: ['Changed', 'عُدّل'], delete: ['Deleted', 'حُذف'], attach: ['File added', 'أُضيف ملف'], reversed: ['Reversed', 'عُكس'], rights: ['Rights changed', 'تغيير الصلاحيات'], sign_in_failed: ['Failed sign-in', 'فشل تسجيل الدخول'],
  hidden_now: ['Done. You no longer have access to this record.', 'تم. لم يعد لديك حق الوصول إلى هذا السجل.'],
  tasks: ['Waiting for you', 'بانتظارك'], no_tasks: ['Nothing waits for you.', 'لا شيء بانتظارك.'], since: ['since {n}', 'منذ {n}'], by: ['by {n}', 'بواسطة {n}'], table: ['Show as a table', 'عرض كجدول'], none_value: ['(empty)', '(فارغ)'],
  import_help: ['A CSV file. The first line has the names of the fields: {n}', 'ملف CSV. السطر الأول يحتوي على أسماء الحقول: {n}'], try_first: ['Only check, change nothing', 'فحص فقط دون تغيير'], import_done: ['{n} of {m} lines imported.', 'تم استيراد {n} من {m} سطر.'],
  import_fine: ['All {m} lines are valid. Nothing was changed yet.', 'جميع الأسطر ({m}) صحيحة. لم يتغير شيء بعد.'], import_bad: ['Nothing was imported. Correct these lines:', 'لم يتم استيراد شيء. صحّح هذه الأسطر:'], line: ['Line {n}', 'السطر {n}'],
  old_password: ['Present password', 'كلمة المرور الحالية'], new_password: ['New password', 'كلمة المرور الجديدة'], password_help: ['At least 12 characters, without your user name.', '12 حرفاً على الأقل ودون اسم المستخدم.'], change_password: ['Change password', 'تغيير كلمة المرور'],
  must_change: ['Choose a password of your own first.', 'اختر كلمة مرور خاصة بك أولاً.'], substitute: ['Substitute', 'البديل'], substitute_help: ['While you are away, another person gets your roles until the given time.', 'أثناء غيابك يحصل شخص آخر على أدوارك حتى الوقت المحدد.'], until: ['Until', 'حتى'],
  wrong_code: ['Employee number or code is wrong.', 'الرقم الوظيفي أو الرمز غير صحيح.'], code_locked: ['The code is locked for some time after wrong attempts.', 'الرمز مقفل لبعض الوقت بعد محاولات خاطئة.'], no_code: ['Set your authentication code on the page of your account first.', 'عيّن رمز المصادقة في صفحة حسابك أولاً.'],
  code_form: ['A code has 6 to 12 digits.', 'يتكون الرمز من 6 إلى 12 رقماً.'], code_simple: ['This code is too simple.', 'هذا الرمز بسيط جداً.'], no_employee_no: ['An administrator must first enter your employee number.', 'يجب أن يُدخل مسؤول النظام رقمك الوظيفي أولاً.'],
  employee_no: ['Employee number', 'الرقم الوظيفي'], auth_code: ['Authentication code', 'رمز المصادقة'], auth_code_new: ['New authentication code', 'رمز مصادقة جديد'], auth_code_help: ['6 to 12 digits. Nobody else can see it.', 'من 6 إلى 12 رقماً. لا يمكن لأحد غيرك رؤيته.'],
  code_is_set: ['Your code is set.', 'تم تعيين رمزك.'], code_not_set: ['You have no code yet.', 'ليس لديك رمز بعد.'], unlock: ['Unlock this account now', 'فتح قفل هذا الحساب الآن'], clear_code: ['Clear the authentication code', 'مسح رمز المصادقة'], automatic: ['The application does this step itself.', 'يقوم النظام بهذه الخطوة بنفسه.'],
  too_early: ['This is not possible yet.', 'هذا غير ممكن بعد.'], settings: ['Settings', 'الإعدادات'], setting: ['This value is outside the permitted range.', 'هذه القيمة خارج النطاق المسموح.'], setting_source: ['Name the source of this value, for example the policy and its date.', 'اذكر مصدر هذه القيمة، مثل السياسة وتاريخها.'],
  source: ['Source', 'المصدر'], range: ['{n} to {m}', 'من {n} إلى {m}'], waits_second: ['{n} waits for a second person (asked by {m}).', 'القيمة {n} بانتظار شخص ثانٍ (طلبها {m}).'], needs_second: ['Counts only after a second administrator has confirmed it.', 'لا تسري إلا بعد تأكيد مسؤول ثانٍ.'],
  refuse: ['Refuse', 'رفض'], too_many: ['The table has too many rows. Use a filter.', 'عدد الصفوف كبير جداً. استخدم التصفية.'], number_format: ['Needs {year} and {number}. The number starts again each year, so without {year} two records could get the same one. {number:4} has four digits. Examples: HPT-{year}-{number}, HPT-{year}{month}-{number:4}.', 'يحتاج إلى {year} و {number}. يبدأ الرقم من جديد كل سنة، لذلك قد يتكرر الرقم نفسه بدون {year}. تعني {number:4} أربع خانات. مثال: HPT-{year}-{number} أو HPT-{year}{month}-{number:4}.'],
  span_minutes: ['{n} min', '{n} د'], span_hours: ['{n} h {m} min', '{n} س {m} د'], next_day: ['next day', 'اليوم التالي'], days_on: ['+{n} days', '+{n} أيام'],
  years: ['{n} years', '{n} سنة'], days_left: ['{n} days left', 'باقٍ {n} يوم'], ended: ['ended', 'منتهٍ'], show_others: ['Show others', 'عرض الآخرين'], hide_others: ['Hide others', 'إخفاء الآخرين'], others_none: ['There are no others.', 'لا يوجد آخرون.'], others_unfit: ['does not fit the other values of this form', 'لا يناسب القيم الأخرى في هذا النموذج'],
  limited_to: ['Limited to', 'مقيَّد بـ'], all_of: ['All: {n}', 'الكل: {n}'], outside: ['This record is outside the data you may use.', 'هذا السجل خارج البيانات المسموح لك بها.'],
  users: ['People', 'المستخدمون'], units: ['Units', 'الوحدات'], name: ['Name', 'الاسم'], name_ar: ['Arabic name', 'الاسم بالعربية'], unit: ['Unit', 'الوحدة'], roles: ['Roles', 'الأدوار'], active: ['Active', 'نشط'], admin: ['Administrator', 'مسؤول النظام'],
  kind: ['Kind', 'النوع'], company: ['Company', 'شركة'], branch: ['Branch', 'فرع'], department: ['Department', 'قسم'], parent: ['Belongs to', 'يتبع'], code: ['Code', 'الرمز'], own_account: ['Another administrator must change your account.', 'يجب أن يغيّر حسابك مسؤول آخر.'],
  help: ['Help', 'المساعدة'], help_ask: ['How do I …', 'كيف يمكنني …'], ask: ['Ask', 'اسأل'], help_none: ['The manual has no answer to this. Please ask your administrator.', 'لا توجد إجابة عن هذا في الدليل. يرجى سؤال المسؤول.'],
  help_own: ['For your work', 'لعملك'], help_others: ['For other roles', 'لأدوار أخرى'], analysis: ['Analysis', 'التحليل'], analyse: ['Get an analysis', 'طلب تحليل'], analyse_again: ['Analyse again', 'إعادة التحليل'], by_rules: ['fixed rules', 'قواعد ثابتة'],
  role: ['Role', 'الدور'], role_rights: ['Rights of roles', 'صلاحيات الأدوار'], closed_role: ['inactive', 'موقوف'], role_people: ['{n} users hold this role.', 'عدد المستخدمين الذين لديهم هذا الدور: {n}.'], role_changed: ['{n} rights differ from the design.', 'عدد الصلاحيات المختلفة عن التصميم: {n}.'],
  changed_right: ['changed', 'معدَّلة'], reason: ['Reason', 'السبب'], deactivate: ['Deactivate', 'إيقاف'], activate: ['Activate', 'تفعيل'],
  time: ['Time', 'الوقت'], action: ['Action', 'الإجراء'], record: ['Record', 'السجل'], errors: ['Please correct:', 'يرجى التصحيح:'], hints: ['Please note:', 'يرجى الانتباه:'], missing: ['This page does not exist, or you may not see it.', 'هذه الصفحة غير موجودة أو لا يحق لك رؤيتها.'],
  leave_sure: ['There are changes that are not saved. Leave the page?', 'توجد تغييرات غير محفوظة. هل تريد مغادرة الصفحة؟'], theme: ['Appearance', 'المظهر'], light: ['Light', 'فاتح'], dark: ['Dark', 'داكن'], premium: ['Premium', 'مميز'], password_optional: ['Empty: the password stays', 'فارغ: تبقى كلمة المرور'],
  path: ['Where you are', 'مكانك الآن'], find: ['Find a page or a record', 'ابحث عن صفحة أو سجل'], find_in: ['Search “{n}” in {m}', 'بحث عن «{n}» في {m}'], hello: ['Welcome, {n}', 'مرحباً، {n}'],
  quick: ['Quick actions', 'إجراءات سريعة'], more: ['More actions', 'إجراءات أخرى'], board: ['Board', 'لوحة'], as_table: ['Table', 'جدول'], view: ['View', 'طريقة العرض'], flow: ['Progress of the record', 'مراحل السجل'],
  last_change: ['Last change by {n}, {m}', 'آخر تعديل بواسطة {n}، {m}'], more_records: ['{n} more in the table', '{n} أخرى في الجدول'], sign_in_note: ['Sign in to continue to your work.', 'سجّل الدخول لمتابعة عملك.'], details: ['Details', 'التفاصيل'],
  show_typed: ['Show what I type', 'إظهار ما أكتبه'],
  // why the server refused a value
  required: ['A value is needed.', 'القيمة مطلوبة.'], invalid: ['This is not valid.', 'القيمة غير صحيحة.'], too_long: ['At most {n} characters.', '{n} حرفاً كحد أقصى.'], too_short: ['At least {n} characters.', '{n} أحرف على الأقل.'],
  too_small: ['At least {n}.', '{n} على الأقل.'], too_large: ['At most {n}.', '{n} كحد أقصى.'], not_allowed: ['Choose one of the given values.', 'اختر إحدى القيم المتاحة.'], not_found: ['This does not exist, or you may not see it.', 'غير موجود أو لا يحق لك رؤيته.'],
  dependent: ['This does not belong to the values above.', 'لا يتبع القيم المختارة أعلاه.'], duplicate: ['This exists already.', 'موجود مسبقاً.'], unknown: ['Not known.', 'غير معروف.'], not_permitted: ['Your role does not permit this.', 'دورك لا يسمح بذلك.'],
  // why the server refused a request
  validation: ['Some values are not valid.', 'بعض القيم غير صحيحة.'], conflict: ['Somebody else has changed this record. Open it again.', 'قام شخص آخر بتغيير هذا السجل. افتحه من جديد.'], locked: ['This record is closed for changes.', 'هذا السجل مغلق أمام التغيير.'],
  forbidden: ['Your role does not permit this.', 'دورك لا يسمح بذلك.'], offline: ['The server does not answer. Try again in a moment.', 'الخادم لا يستجيب. أعد المحاولة بعد قليل.'], server: ['The server could not do this. The reason is in its log.', 'تعذر على الخادم تنفيذ ذلك. السبب في سجله.'],
  wrong_state: ['Not possible in this state.', 'غير ممكن في هذه الحالة.'], same_person: ['Another person must do this.', 'يجب أن يقوم بذلك شخص آخر.'], in_use: ['Other records need this one, so it stays.', 'سجلات أخرى تحتاج إليه، لذلك يبقى.'], waiting: ['The record waits for an approval.', 'السجل بانتظار الموافقة.'],
  file: ['This file is not permitted: PDF, pictures, Word, Excel, CSV or text, at most 10 MB.', 'هذا الملف غير مسموح: PDF أو صورة أو Word أو Excel أو CSV أو نص، 10 ميغابايت كحد أقصى.'], nothing_pending: ['Nothing waits for an approval.', 'لا يوجد ما ينتظر الموافقة.'],
  booked: ['This is already used at this time.', 'محجوز في هذا الوقت.'],
  not_reversible: ['This record cannot be reversed, or it is reversed already.', 'لا يمكن عكس هذا السجل أو أنه معكوس مسبقاً.'], already: ['You have already approved.', 'لقد وافقت مسبقاً.'], needs_comment: ['Write a comment.', 'اكتب تعليقاً.'], sign_in_wrong: ['User name or password is wrong, or the account is locked for some minutes.', 'اسم المستخدم أو كلمة المرور غير صحيحة، أو أن الحساب مقفل لبضع دقائق.'],
  op_eq: ['is', 'يساوي'], op_ne: ['is not', 'لا يساوي'], op_lt: ['less than', 'أقل من'], op_le: ['at most', 'لا يزيد عن'], op_gt: ['more than', 'أكبر من'], op_ge: ['at least', 'لا يقل عن'], op_contains: ['contains', 'يحتوي على'], op_empty: ['is empty', 'فارغ'], op_filled: ['is not empty', 'غير فارغ'],
  compose_note: ['Everything is on this page. Save a draft at any time; the checks run while you write.', 'كل شيء في هذه الصفحة. يمكنك حفظ مسودة في أي وقت، وتعمل التحققات أثناء الكتابة.'],
  no_change: ['This record can no longer be changed in this state.', 'لا يمكن تغيير هذا السجل في حالته الحالية.'],
  review: ['Review', 'المراجعة'],
  checking: ['Checking…', 'جارٍ التحقق…'],
  no_problems: ['All checks passed', 'اجتاز كل التحققات'],
  still_missing: ['Required values still missing: {n}', 'القيم المطلوبة الناقصة: {n}'],
  problems: ['To correct: {n}', 'يجب تصحيحه: {n}'],
  save_draft: ['Save draft', 'حفظ مسودة'],
  saved_draft: ['{n} is saved as a draft.', 'تم حفظ {n} كمسودة.'],
  submitted: ['{n} is saved and sent on.', 'تم حفظ {n} وإرساله.'],
  may_override: ['An authorised person may allow it with a reason.', 'يمكن لشخص مخوّل السماح به مع ذكر السبب.'],
  move_up: ['Move up', 'نقل لأعلى'],
  move_down: ['Move down', 'نقل لأسفل'],
  follows: ['as in {n}', 'كما في {n}'],
  unfollow: ['Change', 'تغيير'],
  unfollow_sure: ['This starts where the line before it ends. Do you want to choose another start?', 'تبدأ هذه من حيث تنتهي السابقة. هل تريد اختيار بداية أخرى؟'],
  add_line: ['Add: {n}', 'إضافة: {n}'],
  way_road: ['By road {n} km, about {m}', 'بالطريق {n} كم، نحو {m}'],
  way_straight: ['{n} km in a straight line. No routing service is set up, so please enter the road distance yourself.', '{n} كم بخط مستقيم. لا توجد خدمة مسارات مفعّلة، لذا أدخل مسافة الطريق بنفسك.'],
  way_failed: ['{n} km in a straight line. The routing service does not answer now.', '{n} كم بخط مستقيم. خدمة المسارات لا تستجيب الآن.'],
  take_over: ['Use this distance', 'استخدام هذه المسافة'],
  work: ['Work', 'العمل'],
  waiting_list: ['Waiting list', 'قائمة الانتظار'],
  desk_search: ['Number, call sign, vehicle …', 'الرقم أو رمز النداء أو المركبة …'],
  nothing_waits: ['Nothing waits here.', 'لا يوجد شيء بالانتظار هنا.'],
  choose_one: ['Choose an entry from the list.', 'اختر عنصراً من القائمة.'],
  only_look: ['You can only look at this one.', 'يمكنك الاطلاع فقط.'],
  comparison: ['Planned and actual', 'المخطط والفعلي'],
  on_time: ['on time', 'في الموعد'],
  late_by: ['{n} late', 'متأخر {n}'],
  early_by: ['{n} early', 'مبكر {n}'],
  duration: ['Duration', 'المدة'],
  map_empty: ['No trip is active now.', 'لا توجد رحلة نشطة الآن.'],
  map_about: ['Map with {n} trips', 'خريطة بها {n} رحلات'],
  map_note: ['Trips that are under way or about to start.', 'الرحلات الجارية أو التي ستبدأ قريباً.'],
  zoom_in: ['Closer', 'تقريب'],
  zoom_out: ['Further away', 'إبعاد'],
  whole_map: ['Show everything', 'عرض الكل'],
  leg_planned: ['Planned', 'مخططة'],
  leg_late: ['Delayed', 'متأخرة'],
  leg_moving: ['Under way', 'في الطريق'],
  leg_done: ['Arrived', 'وصلت'],
  last_place: ['Last recorded position', 'آخر موقع مسجل'],
  no_satellite: ['Positions come from what stations recorded. This is not live GPS.', 'المواقع من تسجيلات المحطات، وليست تتبعاً مباشراً عبر GPS.'],
  map_source: ['Outlines: Natural Earth, public domain.', 'حدود الخريطة: Natural Earth، ملكية عامة.'],
  no_place: ['Without a place on the map: {n}', 'بلا موقع على الخريطة: {n}'],
  show_only: ['Show only this', 'عرض هذه فقط'],
  show_all: ['Show all', 'عرض الكل'],
  left_at: ['Left {n} on {m}', 'غادرت {n} في {m}'],
  arrived_at: ['Arrived at {n} on {m}', 'وصلت إلى {n} في {m}'],
  no_position: ['No station has recorded it yet.', 'لم تسجلها أي محطة بعد.'],
  stops_at: ['Stops: {n}', 'التوقفات: {n}'],
  manual: ['User manual (F1)', 'دليل المستخدم (F1)'],
  videos: ['Training videos (F2)', 'فيديوهات التدريب (F2)'],
  manual_note: ['F1 opens it on every page, at the part about that page.', 'يفتحه F1 في كل صفحة عند الجزء الخاص بها.'],
  videos_note: ['F2 opens them on every page, with the one about that page first.', 'يفتحها F2 في كل صفحة مع الفيديو الخاص بها أولاً.'],
  no_manual: ['No manual has been added yet.', 'لم يُضف دليل بعد.'],
  no_videos: ['No videos have been added yet.', 'لم تُضف فيديوهات بعد.'],
  open_pdf: ['Open the PDF at page {n}', 'فتح ملف PDF عند الصفحة {n}'],
  download: ['Download', 'تنزيل'],
  spoken: ['Spoken language', 'لغة الصوت'],
  choose_about: ['Choose: {n}', 'اختر: {n}'],
  talk_open: ['Ask {n}', 'اسأل {n}'],
  talk_speak: ['Speak', 'تحدث'],
  talk_stop: ['Stop listening', 'إيقاف الاستماع'],
  talk_listens: ['Listening… speak now.', 'أستمع… تحدث الآن.'],
  talk_aloud: ['Read answers aloud', 'قراءة الإجابات بصوت'],
  talk_no_voice: ['This browser cannot listen. You can type instead.', 'هذا المتصفح لا يدعم الاستماع. يمكنك الكتابة بدلاً من ذلك.'],
  talk_no_sound: ['This computer has no voice for this language.', 'لا يوجد صوت لهذه اللغة في هذا الجهاز.'],
  talk_denied: ['The browser does not allow the microphone.', 'المتصفح لا يسمح باستخدام الميكروفون.'],
  talk_unheard: ['I heard nothing. Please try again.', 'لم أسمع شيئاً. يرجى المحاولة مرة أخرى.'],
  confirm_send: ['Confirm and submit', 'تأكيد وإرسال'],
  assistant_sent: ['Saved and submitted: {n}. People decide from here.', 'تم الحفظ والإرسال: {n}. القرار الآن للمسؤولين.'],
  whole_page: ['Open as a page', 'فتح كصفحة'],
} satisfies Record<string, [string, string]>
export type Word = keyof typeof TEXTS

export class Text {
  constructor(readonly language: Language, readonly currency: string, readonly timezone: string) {}

  private get locale() {
    return this.language === 'ar' ? 'ar-AE-u-nu-latn' : 'en-GB'
  }

  say(word: Word, values: { n?: string | number; m?: string | number; k?: number } = {}): string {
    // In an Arabic sentence a Latin name keeps its own direction, otherwise it mixes with the date beside it.
    const own = (x: string | number = '') => (this.language === 'ar' && typeof x === 'string' && x ? `\u2068${x}\u2069` : String(x))
    return TEXTS[word][this.language === 'ar' ? 1 : 0].replace('{n}', own(values.n)).replace('{m}', own(values.m)).replace('{k}', own(values.k))
  }

  /** The word when there is one, otherwise the text itself. */
  maybe(word: string): string {
    return word in TEXTS ? this.say(word as Word) : word.replaceAll('_', ' ')
  }

  label(x: Labels): string {
    return this.language === 'ar' ? x.label_ar : x.label
  }

  plural(e: Entity): string {
    return this.language === 'ar' ? e.plural_ar : e.plural
  }

  amount(value: string | number, digits?: number, currency = false): string {
    const style = currency ? { style: 'currency' as const, currency: this.currency } : { minimumFractionDigits: digits, maximumFractionDigits: digits ?? 6 }
    return new Intl.NumberFormat(this.locale, style).format(value as Intl.StringNumericLiteral)
  }

  date(day: string): string {
    return new Intl.DateTimeFormat(this.locale, { dateStyle: 'medium', timeZone: 'UTC' }).format(new Date(`${day.slice(0, 10)}T00:00:00Z`))
  }

  /** Minutes as hours and minutes. */
  span(minutes: number): string {
    const all = Math.abs(minutes)
    return (minutes < 0 ? '−' : '') + (all < 60 ? this.say('span_minutes', { n: this.amount(all) }) : this.say('span_hours', { n: this.amount(Math.floor(all / 60)), m: this.amount(all % 60) }))
  }

  /** How many days the end lies after the start of a period, for the people who read it here. */
  daysOn(start: string, end: string): string {
    const [a, b] = [start, end].map(x => Date.parse(localTime(x, this.timezone).slice(0, 10)))
    const days = Math.round((b! - a!) / 86400000)
    return days < 1 ? '' : ` (${days === 1 ? this.say('next_day') : this.say('days_on', { n: this.amount(days) })})`
  }

  /** The age behind a birthday, and the days that are left behind the end of a paper. */
  private counted(format: string, day: string): string {
    const today = localTime(new Date().toISOString().slice(0, 19), this.timezone).slice(0, 10)
    if (format === 'birthday') return ` (${this.say('years', { n: this.amount(Number(today.slice(0, 4)) - Number(day.slice(0, 4)) - (today.slice(5) < day.slice(5, 10) ? 1 : 0)) })})`
    const left = Math.round((Date.parse(day.slice(0, 10)) - Date.parse(today)) / 86400000)
    return format !== 'expiry' ? '' : ` (${left < 0 ? this.say('ended') : this.say('days_left', { n: this.amount(left) })})`
  }

  time(utc: string): string {
    return new Intl.DateTimeFormat(this.locale, { dateStyle: 'medium', timeStyle: 'short', timeZone: this.timezone }).format(new Date(`${utc}Z`))
  }

  show(field: Field, value: Value, name = ''): string {
    if (value === null || value === undefined || value === '') return ''
    if (field.values.length) {
      const known = field.values.find(v => String(v.value) === String(value))
      return known ? this.label(known) : String(value)
    }
    switch (field.type) {
      case 'boolean': return this.say(value ? 'yes' : 'no')
      case 'date': return this.date(String(value)) + this.counted(field.format, String(value))
      case 'datetime': return this.time(String(value))
      case 'reference': return name || `#${value}`
      case 'integer': if (field.format === 'duration') return this.span(value as number)
        return field.format === 'percent' ? `${this.amount(value as number)} %` : this.amount(value as number)
      case 'decimal': return field.format === 'percent' ? `${this.amount(String(value))} %` : this.amount(String(value), field.scale, field.format === 'currency')
      default: return String(value)
    }
  }

  refusal(e: Refusal): string {
    if (e.code === 'check') return this.language === 'ar' && e.arabic ? e.arabic : e.message
    if (e.reasons.length) return e.reasons.map(r => (r === 'duplicate' ? this.say('duplicate') : r)).join(' ')
    if (this.language === 'ar' && e.arabic) return e.arabic
    if (this.language === 'en' && ['confirm', 'conflict', 'wrong_code', 'code_locked', 'too_early', 'wrong_state', 'setting', 'too_many', 'number_format', 'file'].includes(e.code)) return e.message // it says more than the general text
    const word = { sign_in: 'sign_in_wrong', comment: 'needs_comment' }[e.code] ?? e.code
    if (word === 'booked' && this.language === 'en') return e.message // it names the other record and its time
    return word in TEXTS ? this.say(word as Word) : e.message
  }

  /** Why the server refused one value. */
  wrong(code: string, field?: Field): string {
    const limit = { too_long: field?.length, too_short: field?.min, too_small: field?.min, too_large: field?.max }[code]
    return code in TEXTS ? this.say(code as Word, { n: String(limit ?? '') }) : code
  }
}

/** The clock of the time zone of the application, as an input field shows it, from a UTC time. */
export function localTime(utc: string, timezone: string): string {
  const parts = new Intl.DateTimeFormat('en-CA', { timeZone: timezone, year: 'numeric', month: '2-digit', day: '2-digit', hour: '2-digit', minute: '2-digit', hourCycle: 'h23' })
    .formatToParts(new Date(`${utc}Z`))
  const part = (type: string) => parts.find(p => p.type === type)?.value ?? ''
  return `${part('year')}-${part('month')}-${part('day')}T${part('hour')}:${part('minute')}`
}

/** The UTC time of a clock time in the time zone of the application. */
export function utcTime(local: string, timezone: string): string {
  const wanted = Date.parse(`${local}Z`)
  if (Number.isNaN(wanted)) return ''
  const shown = (at: number) => Date.parse(`${localTime(new Date(at).toISOString().slice(0, 19), timezone)}Z`)
  let at = wanted
  for (let i = 0; i < 2; i++) at += wanted - shown(at) // the second time for days on which the clock changes
  return new Date(at).toISOString().slice(0, 19)
}

export interface Shared { meta: Meta; text: Text; reload: () => Promise<void>; tell: (message: string) => void }
export const Context = createContext<Shared | null>(null)
export function useApp(): Shared {
  const found = useContext(Context)
  if (!found) throw new Error('Outside the application.')
  return found
}
