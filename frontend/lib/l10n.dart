/// All interface text in English, Kurdish Sorani and Arabic. Every entry needs
/// all three, so a missing translation cannot compile. The Kurdish and Arabic
/// wording is a draft awaiting review by a native speaker.
library;

import 'package:material_ui/material_ui.dart';

enum AppLanguage {
  en('en', 'English'),
  ckb('ckb', 'کوردی'),
  ar('ar', 'العربية');

  const AppLanguage(this.code, this.label);

  final String code;
  final String label;

  Locale get locale => Locale(code);

  static AppLanguage fromCode(String code) =>
      values.firstWhere((l) => l.code == code, orElse: () => en);
}

enum T {
  // General
  brand('Dastkar', 'دەستکار', 'دەستکار'),
  tagline(
    'Made by hand, close to home',
    'دەستکردی ماڵەکانی خۆمان',
    'صُنع باليد، قريب من البيت',
  ),
  taglineSub(
    'Discover small and home-based makers in Erbil.',
    'دروستکەرە بچووک و ماڵییەکانی هەولێر بناسە.',
    'تعرّف على صنّاع البيوت في أربيل.',
  ),
  back('Back', 'گەڕانەوە', 'رجوع'),
  cancel('Cancel', 'پاشگەزبوونەوە', 'إلغاء'),
  retry('Try again', 'دووبارە هەوڵبدەرەوە', 'أعد المحاولة'),
  save('Save changes', 'پاشەکەوتکردن', 'حفظ التغييرات'),
  saved('Changes saved.', 'گۆڕانکارییەکان پاشەکەوتکران.', 'تم حفظ التغييرات.'),
  yes('Yes', 'بەڵێ', 'نعم'),
  no('No', 'نەخێر', 'لا'),
  loading('Loading', 'بارکردن', 'جارٍ التحميل'),
  language('Language', 'زمان', 'اللغة'),
  comingSoon('Coming soon', 'بەم زووانە', 'قريباً'),

  // Navigation
  home('Home', 'سەرەکی', 'الرئيسية'),
  artisanStudio('Artisan Studio', 'ستۆدیۆی دەستکار', 'مشغل الأُسْطَة'),
  deliveries('Deliveries', 'گەیاندن', 'التوصيل'),
  profile('Profile', 'پرۆفایل', 'حسابي'),
  dashboard('Dashboard', 'داشبۆرد', 'لوحة التحكم'),
  users('Users', 'بەکارهێنەران', 'المستخدمون'),
  admins('Admins', 'بەڕێوەبەران', 'المشرفون'),
  auditLog('Audit log', 'تۆماری کردارەکان', 'سجل العمليات'),

  // Roles and status
  customer('Customer', 'کڕیار', 'زبون'),
  artisan('Artisan', 'دەستکار', 'أُسْطَة'),
  driver('Driver', 'شۆفێر', 'سائق'),
  admin('Admin', 'بەڕێوەبەر', 'مشرف'),
  superAdmin('Super Admin', 'بەڕێوەبەری باڵا', 'المشرف العام'),
  active('Active', 'چالاک', 'نشط'),
  inactive('Inactive', 'ناچالاک', 'غير نشط'),
  suspended('Suspended', 'ڕاگیراو', 'موقوف'),
  deleted('Deleted', 'سڕاوە', 'محذوف'),

  // Welcome, guest, sign in, register
  signIn('Sign in', 'چوونەژوورەوە', 'تسجيل الدخول'),
  createAccount('Create account', 'دروستکردنی هەژمار', 'إنشاء حساب'),
  browseGuest('Browse as guest', 'وەک میوان بگەڕێ', 'تصفّح كزائر'),
  asGuest('Browsing as a guest', 'وەک میوان دەگەڕێیت', 'تتصفح كزائر'),
  guestTitle(
    'Welcome to Dastkar',
    'بەخێربێیت بۆ دەستکار',
    'أهلاً بك في دەستکار',
  ),
  marketSoon(
    'The marketplace is being made',
    'بازاڕەکە لە دروستکردندایە',
    'السوق قيد الإعداد',
  ),
  marketSoonGuest(
    'Shops and products are not available yet.',
    'فرۆشگا و بەرهەمەکان هێشتا بەردەست نین.',
    'المتاجر والمنتجات غير متاحة بعد.',
  ),
  categories('Categories', 'پۆلەکان', 'الأقسام'),
  sellTitle('Sell what you make', 'بەرهەمی دەستت بفرۆشە', 'بِع ما تصنعه'),
  createFirst(
    'Create an account first.',
    'سەرەتا هەژمار دروستبکە.',
    'أنشئ حساباً أولاً.',
  ),
  welcomeBack('Welcome back', 'بەخێربێیتەوە', 'أهلاً بعودتك'),
  signInSub(
    'Sign in to your Dastkar account.',
    'بچۆ ناو هەژمارەکەت لە دەستکار.',
    'سجّل الدخول إلى حسابك.',
  ),
  email('Email', 'ئیمەیڵ', 'البريد الإلكتروني'),
  password('Password', 'وشەی نهێنی', 'كلمة المرور'),
  showPassword('Show password', 'پیشاندانی وشەی نهێنی', 'إظهار كلمة المرور'),
  hidePassword('Hide password', 'شاردنەوەی وشەی نهێنی', 'إخفاء كلمة المرور'),
  forgot(
    'Forgot your password? Reset is not available yet. Contact Dastkar support.',
    'وشەی نهێنیت بیرچووە؟ گەڕاندنەوە هێشتا بەردەست نییە. پەیوەندی بە پشتگیرییەوە بکە.',
    'نسيت كلمة المرور؟ الاستعادة غير متاحة بعد. تواصل مع الدعم.',
  ),
  noAccount(
    'New here? Create account',
    'هەژمارت نییە؟ دروستی بکە',
    'ليس لديك حساب؟ أنشئ حساباً',
  ),
  joinSub(
    'Join the community of local makers and buyers.',
    'بەشداری کۆمەڵگەی دروستکەر و کڕیارە ناوخۆییەکان بە.',
    'انضم إلى مجتمع الصنّاع والمشترين.',
  ),
  fullName('Full name', 'ناوی تەواو', 'الاسم الكامل'),
  phone('Phone number', 'ژمارەی مۆبایل', 'رقم الهاتف'),
  phonePrivate('Kept private.', 'بە تایبەتی دەمێنێتەوە.', 'يبقى خاصاً.'),
  passwordHelp('At least 8 characters.', 'لانیکەم 8 پیت.', '8 أحرف على الأقل.'),
  accountReady(
    'Your account is ready. Welcome!',
    'هەژمارەکەت ئامادەیە. بەخێربێیت!',
    'حسابك جاهز. أهلاً بك!',
  ),

  // Messages
  badLogin(
    'The email or password is not correct. Please try again.',
    'ئیمەیڵ یان وشەی نهێنی دروست نییە. دووبارە هەوڵبدەرەوە.',
    'البريد أو كلمة المرور غير صحيحة. حاول مرة أخرى.',
  ),
  throttled(
    'Too many tries. Please wait {n} seconds.',
    'هەوڵی زۆر درا. تکایە {n} چرکە چاوەڕێ بکە.',
    'محاولات كثيرة. انتظر {n} ثانية.',
  ),
  throttledLater(
    'Too many tries. Please wait a while.',
    'هەوڵی زۆر درا. تکایە کەمێک چاوەڕێ بکە.',
    'محاولات كثيرة. انتظر قليلاً.',
  ),
  sessionEnded(
    'For your safety, please sign in again.',
    'بۆ پاراستنت، تکایە دووبارە بچۆ ژوورەوە.',
    'حفاظاً على أمانك، سجّل الدخول مجدداً.',
  ),
  offline(
    'No connection. Check your internet and try again.',
    'پەیوەندی نییە. ئینتەرنێتەکەت بپشکنە و هەوڵبدەرەوە.',
    'لا يوجد اتصال. تحقق من الإنترنت وحاول.',
  ),
  serverError(
    'Something went wrong on our side. Please try again.',
    'کێشەیەک لای ئێمە ڕوویدا. دووبارە هەوڵبدەرەوە.',
    'حدث خلل لدينا. حاول مرة أخرى.',
  ),
  checkFields(
    'A few details need attention.',
    'هەندێک زانیاری پێویستی بە چاککردنە.',
    'بعض البيانات تحتاج إلى تصحيح.',
  ),
  noPermission('You don’t have permission', 'مۆڵەتت نییە', 'ليست لديك صلاحية'),
  noPermissionSub(
    'Ask the Super Admin if you need this.',
    'ئەگەر پێویستتە داوا لە بەڕێوەبەری باڵا بکە.',
    'اطلبها من المشرف العام عند الحاجة.',
  ),
  notFound(
    'This page is not available.',
    'ئەم پەڕەیە بەردەست نییە.',
    'هذه الصفحة غير متاحة.',
  ),
  accountDeleted(
    'This account has been deleted.',
    'ئەم هەژمارە سڕاوەتەوە.',
    'تم حذف هذا الحساب.',
  ),
  roleConflict(
    'Remove Artisan and Driver roles before making someone an admin.',
    'پێش کردنی بە بەڕێوەبەر، ڕۆڵی دەستکار و شۆفێر لابە.',
    'أزل دوري الأُسْطَة والسائق قبل التعيين مشرفاً.',
  ),

  // Field messages
  required('This is required.', 'ئەمە پێویستە.', 'هذا الحقل مطلوب.'),
  emailInvalid(
    'Enter a valid email address.',
    'ئیمەیڵێکی دروست بنووسە.',
    'أدخل بريداً صحيحاً.',
  ),
  emailTaken(
    'This email already has an account.',
    'ئەم ئیمەیڵە هەژماری هەیە.',
    'لهذا البريد حساب بالفعل.',
  ),
  phoneInvalid(
    'Enter a phone number like {n}.',
    'ژمارەیەک بنووسە وەک {n}.',
    'أدخل رقماً مثل {n}.',
  ),
  phoneTaken(
    'This phone number already has an account.',
    'ئەم ژمارەیە هەژماری هەیە.',
    'لهذا الرقم حساب بالفعل.',
  ),
  passwordShort(
    'Use at least 8 characters.',
    'لانیکەم 8 پیت بەکاربهێنە.',
    'استخدم 8 أحرف على الأقل.',
  ),
  passwordCommon(
    'This password is too easy to guess.',
    'ئەم وشە نهێنییە زۆر ئاسانە.',
    'كلمة المرور سهلة التخمين.',
  ),
  passwordNumeric(
    'Do not use only numbers.',
    'تەنها ژمارە بەکارمەهێنە.',
    'لا تستخدم الأرقام وحدها.',
  ),
  passwordSimilar(
    'Too similar to your name, email or phone.',
    'زۆر لە ناو، ئیمەیڵ یان ژمارەکە دەچێت.',
    'تشبه الاسم أو البريد أو الهاتف.',
  ),
  tooLong('This is too long.', 'ئەمە زۆر درێژە.', 'النص طويل جداً.'),
  fieldInvalid('Check this field.', 'ئەم خانەیە بپشکنە.', 'تحقق من هذا الحقل.'),

  // Customer, artisan, driver
  hello('Hello, {n}', 'سڵاو، {n}', 'مرحباً، {n}'),
  helloSub(
    'Good things made nearby.',
    'شتی جوان لە نزیکتەوە دروستدەکرێت.',
    'أشياء جميلة تُصنع بالقرب منك.',
  ),
  marketSoonCustomer(
    'You will find local makers here.',
    'لێرە دروستکەرە ناوخۆییەکان دەدۆزیتەوە.',
    'ستجد هنا صنّاعاً محليين.',
  ),
  sellSub(
    'An administrator approves artisans. Applying in the app is not open yet.',
    'بەڕێوەبەر دەستکاران پەسەند دەکات. داواکاری لە ئەپەوە هێشتا نەکراوەتەوە.',
    'يعتمد المشرف الأُسْطَوات. التقديم عبر التطبيق غير متاح بعد.',
  ),
  yourAccount('Your account', 'هەژمارەکەت', 'حسابك'),
  yourAccountSub('Details and language', 'زانیاری و زمان', 'البيانات واللغة'),
  approvedArtisan('Approved artisan', 'دەستکاری پەسەندکراو', 'حساب أُسْطَة معتمد'),
  craftHome('Your craft has a home', 'دەستکارییەکەت ماڵی هەیە', 'لحرفتك مكان'),
  approvedSub(
    'You are approved to sell on Dastkar.',
    'ڕێگەت پێدراوە لە دەستکار بفرۆشیت.',
    'تم اعتمادك للبيع في دەستکار.',
  ),
  preparing('Being prepared for you', 'بۆت ئامادە دەکرێت', 'نجهّزه لك'),
  shop('Your shop', 'فرۆشگاکەت', 'متجرك'),
  shopSub(
    'Name, story and area',
    'ناو، چیرۆک و ناوچە',
    'الاسم والقصة والمنطقة',
  ),
  products('Products', 'بەرهەمەکان', 'المنتجات'),
  productsSub('Photos and prices', 'وێنە و نرخ', 'الصور والأسعار'),
  orders('Orders', 'داواکارییەکان', 'الطلبات'),
  ordersSub(
    'Including custom requests',
    'لەگەڵ داواکاری تایبەت',
    'ومنها الطلبات الخاصة',
  ),
  driverActive('Driver role active', 'ڕۆڵی شۆفێر چالاکە', 'دور السائق مفعّل'),
  driverActiveSub(
    'An administrator gave your account this role.',
    'بەڕێوەبەر ئەم ڕۆڵەی بە هەژمارەکەت داوە.',
    'منح المشرف حسابك هذا الدور.',
  ),
  noDeliveries(
    'No deliveries yet',
    'هێشتا هیچ گەیاندنێک نییە',
    'لا توجد توصيلات بعد',
  ),
  noDeliveriesSub(
    'Delivery features are not available yet.',
    'تایبەتمەندییەکانی گەیاندن هێشتا بەردەست نین.',
    'ميزات التوصيل غير متاحة بعد.',
  ),
  driverNote(
    'Artisans still arrange their own deliveries.',
    'دەستکاران خۆیان گەیاندن ڕێکدەخەن.',
    'ترتيب التوصيل يتولاه الأُسْطَوات بأنفسهم.',
  ),

  // Profile and logout
  memberSince('Member since', 'ئەندام لە', 'عضو منذ'),
  profileReadOnly(
    'To change these details, contact an administrator.',
    'بۆ گۆڕینی ئەم زانیارییانە پەیوەندی بە بەڕێوەبەرەوە بکە.',
    'لتغيير هذه البيانات تواصل مع المشرف.',
  ),
  languageSaving(
    'Saving your language…',
    'زمانەکەت پاشەکەوت دەکرێت…',
    'جارٍ حفظ اللغة…',
  ),
  languageSaved(
    'Saved to your account. It follows you to every device.',
    'لە هەژمارەکەت پاشەکەوتکرا. لە هەموو ئامێرێک دەبێت.',
    'حُفظت في حسابك وتظهر على كل أجهزتك.',
  ),
  languageFailed(
    'Your language was not saved, so we kept the previous one.',
    'زمانەکەت پاشەکەوت نەکرا، بۆیە ئەوەی پێشوو مایەوە.',
    'لم تُحفظ اللغة فأبقينا السابقة.',
  ),
  profileServer(
    'The Super Admin details are changed on the server.',
    'زانیارییەکانی بەڕێوەبەری باڵا لەسەر سێرڤەر دەگۆڕدرێن.',
    'تُغيَّر بيانات المشرف العام على الخادم.',
  ),
  logOut('Log out', 'چوونەدەرەوە', 'تسجيل الخروج'),
  logOutQuestion(
    'Log out of Dastkar?',
    'لە دەستکار دەچیتە دەرەوە؟',
    'تسجيل الخروج من دەستکار؟',
  ),
  logOutSub(
    'You will need your password to come back. Other devices stay signed in.',
    'بۆ گەڕانەوە پێویستت بە وشەی نهێنییە. ئامێرەکانی تر لە ژوورەوە دەمێننەوە.',
    'ستحتاج كلمة المرور للعودة. تبقى الأجهزة الأخرى مسجلة.',
  ),
  staySignedIn('Stay signed in', 'لە ژوورەوە بمێنەوە', 'البقاء مسجلاً'),

  // Admin dashboards
  allAccounts('All accounts', 'هەموو هەژمارەکان', 'كل الحسابات'),
  ordinaryUsers('Users', 'بەکارهێنەران', 'المستخدمون'),
  artisans('Artisans', 'دەستکاران', 'الأُسْطَوات'),
  drivers('Drivers', 'شۆفێرەکان', 'السائقون'),
  quickActions('Quick actions', 'کرداری خێرا', 'إجراءات سريعة'),
  createUser('Create user', 'دروستکردنی بەکارهێنەر', 'إنشاء مستخدم'),
  createAdmin('Create admin', 'دروستکردنی بەڕێوەبەر', 'إنشاء مشرف'),
  viewUsers('View users', 'بینینی بەکارهێنەران', 'عرض المستخدمين'),
  reviewSuspended(
    'Review suspended',
    'پێداچوونەوەی ڕاگیراوەکان',
    'مراجعة الموقوفين',
  ),
  yourPermissions('Your permissions', 'مۆڵەتەکانت', 'صلاحياتك'),
  manageUsers('Manage users', 'بەڕێوەبردنی بەکارهێنەران', 'إدارة المستخدمين'),
  manageArtisans('Manage artisans', 'بەڕێوەبردنی دەستکاران', 'إدارة الأُسْطَوات'),
  manageDrivers('Manage drivers', 'بەڕێوەبردنی شۆفێران', 'إدارة السائقين'),
  onlySuperChanges(
    'Only the Super Admin can change these.',
    'تەنها بەڕێوەبەری باڵا دەتوانێت بیانگۆڕێت.',
    'يغيّرها المشرف العام فقط.',
  ),
  recentActivity('Recent activity', 'چالاکی دوایی', 'أحدث النشاطات'),
  viewAll('View all', 'بینینی هەموو', 'عرض الكل'),
  recoveryNote(
    'Super Admin password recovery is done on the server, not in the app.',
    'گەڕاندنەوەی وشەی نهێنی بەڕێوەبەری باڵا لەسەر سێرڤەر دەکرێت، نەک لە ئەپ.',
    'استعادة كلمة مرور المشرف العام تتم على الخادم وليس في التطبيق.',
  ),

  // User list
  search('Search', 'گەڕان', 'بحث'),
  searchHint(
    'Name, email or phone',
    'ناو، ئیمەیڵ یان ژمارە',
    'الاسم أو البريد أو الهاتف',
  ),
  role('Role', 'ڕۆڵ', 'الدور'),
  status('Status', 'دۆخ', 'الحالة'),
  all('All', 'هەموو', 'الكل'),
  allButDeleted(
    'All except deleted',
    'هەموو جگە لە سڕاوەکان',
    'الكل عدا المحذوف',
  ),
  view('View', 'بینین', 'عرض'),
  showing('Showing {n}', 'پیشاندانی {n}', 'عرض {n}'),
  previous('Previous', 'پێشوو', 'السابق'),
  next('Next', 'دواتر', 'التالي'),
  noUsers('No users found', 'هیچ بەکارهێنەرێک نەدۆزرایەوە', 'لا نتائج'),
  noUsersSub(
    'Try another name, email or phone, or clear the filters.',
    'ناوێکی تر تاقیبکەرەوە یان پاڵێوەرەکان لابە.',
    'جرّب بحثاً آخر أو امسح عوامل التصفية.',
  ),
  clearFilters('Clear filters', 'لابردنی پاڵێوەرەکان', 'مسح التصفية'),
  loadFailed('Could not load this', 'بارنەکرا', 'تعذّر التحميل'),
  noEntries(
    'Nothing recorded yet',
    'هێشتا هیچ تۆمارێک نییە',
    'لا توجد سجلات بعد',
  ),

  // Details, forms, roles
  userDetails('User details', 'وردەکاری بەکارهێنەر', 'تفاصيل المستخدم'),
  edit('Edit', 'دەستکاری', 'تعديل'),
  editUser('Edit user', 'دەستکاریکردنی بەکارهێنەر', 'تعديل المستخدم'),
  preferredLanguage('Preferred language', 'زمانی دڵخواز', 'اللغة المفضلة'),
  created('Created', 'دروستکراوە', 'تاريخ الإنشاء'),
  updated('Updated', 'نوێکراوەتەوە', 'آخر تحديث'),
  lastSignIn('Last sign in', 'دوا چوونەژوورەوە', 'آخر دخول'),
  never('Never', 'هەرگیز', 'لم يحدث'),
  roles('Roles', 'ڕۆڵەکان', 'الأدوار'),
  manageRoles('Manage roles', 'بەڕێوەبردنی ڕۆڵەکان', 'إدارة الأدوار'),
  accountStatus('Account status', 'دۆخی هەژمار', 'حالة الحساب'),
  statusHelp(
    'Deactivating or suspending signs the person out everywhere.',
    'ناچالاککردن یان ڕاگرتن کەسەکە لە هەموو شوێنێک دەردەکات.',
    'التعطيل أو الإيقاف يسجّل خروج المستخدم من كل الأجهزة.',
  ),
  activate('Activate', 'چالاککردن', 'تفعيل'),
  deactivate('Deactivate', 'ناچالاککردن', 'تعطيل'),
  suspend('Suspend', 'ڕاگرتن', 'إيقاف'),
  deactivateQuestion(
    'Deactivate this account?',
    'ئەم هەژمارە ناچالاک دەکەیت؟',
    'تعطيل هذا الحساب؟',
  ),
  suspendQuestion(
    'Suspend this account?',
    'ئەم هەژمارە ڕادەگریت؟',
    'إيقاف هذا الحساب؟',
  ),
  signedOutEverywhere(
    'The person is signed out and cannot sign in until reactivated.',
    'کەسەکە دەردەکرێت و تا چالاک نەکرێتەوە ناتوانێت بچێتە ژوورەوە.',
    'سيُسجَّل خروجه ولن يتمكن من الدخول حتى إعادة التفعيل.',
  ),
  deleteAccount('Delete account', 'سڕینەوەی هەژمار', 'حذف الحساب'),
  deleteQuestion(
    'Delete this account?',
    'ئەم هەژمارە بسڕیتەوە؟',
    'حذف هذا الحساب؟',
  ),
  deleteNoLogin(
    'The person can no longer sign in.',
    'کەسەکە چیتر ناتوانێت بچێتە ژوورەوە.',
    'لن يتمكن من تسجيل الدخول.',
  ),
  deleteRoles(
    'All roles are removed.',
    'هەموو ڕۆڵەکان لادەبرێن.',
    'تُزال جميع الأدوار.',
  ),
  deleteRecords(
    'Records are kept; the email and phone stay reserved.',
    'تۆمارەکان دەمێننەوە؛ ئیمەیڵ و ژمارە پارێزراو دەمێننەوە.',
    'تبقى السجلات، ويظل البريد والهاتف محجوزين.',
  ),
  deleteNoUndo(
    'This cannot be undone in the app.',
    'لە ئەپەکەدا ناگەڕێتەوە.',
    'لا يمكن التراجع من التطبيق.',
  ),
  keepAccount('Keep account', 'هەژمارەکە بهێڵەوە', 'الإبقاء على الحساب'),
  deletedOk('The account was deleted.', 'هەژمارەکە سڕایەوە.', 'تم حذف الحساب.'),
  userCreated(
    'The account was created.',
    'هەژمارەکە دروستکرا.',
    'تم إنشاء الحساب.',
  ),
  protectedSuper(
    'Only one exists. It cannot be changed, suspended or deleted in the app.',
    'تەنها یەک هەیە. لە ئەپەکە ناگۆڕدرێت، ڕاناگیرێت و ناسڕێتەوە.',
    'حساب واحد فقط، لا يمكن تعديله أو إيقافه أو حذفه من التطبيق.',
  ),
  ownAccount(
    'You cannot change your own account here.',
    'لێرە ناتوانیت هەژماری خۆت بگۆڕیت.',
    'لا يمكنك تغيير حسابك من هنا.',
  ),
  needsPermission(
    'You lack the permission for this.',
    'مۆڵەتی ئەمەت نییە.',
    'لا تملك صلاحية هذا الإجراء.',
  ),
  initialPassword(
    'Initial password',
    'وشەی نهێنی سەرەتایی',
    'كلمة المرور الأولية',
  ),
  passwordHandover(
    'Give the password to the person securely. Password change is not available yet.',
    'وشەی نهێنییەکە بە پارێزراوی بدە بە کەسەکە. گۆڕینی وشەی نهێنی هێشتا بەردەست نییە.',
    'سلّم كلمة المرور بطريقة آمنة. تغييرها غير متاح بعد.',
  ),
  customerAlways('Customer (always)', 'کڕیار (هەمیشە)', 'زبون (دائماً)'),
  noPasswordEdit(
    'Passwords cannot be viewed or changed here.',
    'وشەی نهێنی لێرە نابینرێت و ناگۆڕدرێت.',
    'لا يمكن عرض كلمة المرور أو تغييرها هنا.',
  ),
  artisanHelp(
    'Artisan: approved to sell',
    'دەستکار: ڕێگەپێدراو بۆ فرۆشتن',
    'أُسْطَة: صلاحية البيع',
  ),
  driverHelp(
    'Driver: can be given driver features',
    'شۆفێر: تایبەتمەندی شۆفێری پێدەدرێت',
    'سائق: يمكن منحه ميزات السائق',
  ),
  rolesApply(
    'Role changes apply immediately and are recorded.',
    'گۆڕینی ڕۆڵ دەستبەجێ جێبەجێ دەبێت و تۆمار دەکرێت.',
    'تُطبّق تغييرات الأدوار فوراً وتُسجّل.',
  ),
  adminAccess('Admin access', 'دەسەڵاتی بەڕێوەبەر', 'صلاحيات المشرف'),
  makeAdmin('Make admin', 'بکە بە بەڕێوەبەر', 'تعيين مشرفاً'),
  makeAdminQuestion(
    'Make this person an admin?',
    'ئەم کەسە بکەیت بە بەڕێوەبەر؟',
    'تعيين هذا الشخص مشرفاً؟',
  ),
  revokeAdmin('Revoke admin role', 'لابردنی ڕۆڵی بەڕێوەبەر', 'سحب دور المشرف'),
  revokeQuestion(
    'Revoke the admin role?',
    'ڕۆڵی بەڕێوەبەر لاببەیت؟',
    'سحب دور المشرف؟',
  ),
  revokeSub(
    'The account stays, as a customer.',
    'هەژمارەکە وەک کڕیار دەمێنێتەوە.',
    'يبقى الحساب كحساب زبون.',
  ),
  viewOnly(
    'With none selected, the admin can only view users.',
    'ئەگەر هیچ هەڵنەبژێردرێت، تەنها دەتوانێت ببینێت.',
    'دون تحديد أي صلاحية يمكنه العرض فقط.',
  ),

  // Audit actions
  actionSuperCreated(
    'Super Admin created',
    'بەڕێوەبەری باڵا دروستکرا',
    'إنشاء المشرف العام',
  ),
  actionSuperRecovered(
    'Super Admin password reset',
    'وشەی نهێنی بەڕێوەبەری باڵا نوێکرایەوە',
    'إعادة تعيين كلمة مرور المشرف العام',
  ),
  actionAdminCreated('Admin created', 'بەڕێوەبەر دروستکرا', 'إنشاء مشرف'),
  actionAdminSet(
    'Admin permissions set',
    'مۆڵەتی بەڕێوەبەر دانرا',
    'ضبط صلاحيات مشرف',
  ),
  actionAdminRevoked(
    'Admin role revoked',
    'ڕۆڵی بەڕێوەبەر لابرا',
    'سحب دور مشرف',
  ),
  actionCreated('Account created', 'هەژمار دروستکرا', 'إنشاء حساب'),
  actionUpdated('Account updated', 'هەژمار نوێکرایەوە', 'تحديث حساب'),
  actionDeleted('Account deleted', 'هەژمار سڕایەوە', 'حذف حساب'),

  // Categories
  category('Category', 'پۆل', 'قسم'),
  subcategory('Subcategory', 'ژێرپۆل', 'قسم فرعي'),
  subcategories('Subcategories', 'ژێرپۆلەکان', 'الأقسام الفرعية'),
  archived('Archived', 'ئەرشیڤکراو', 'مؤرشف'),
  manageCategories('Manage categories', 'بەڕێوەبردنی پۆلەکان', 'إدارة الأقسام'),
  createCategory('Create category', 'دروستکردنی پۆل', 'إنشاء قسم'),
  editCategory('Edit category', 'دەستکاریکردنی پۆل', 'تعديل القسم'),
  createSubcategory('Add subcategory', 'زیادکردنی ژێرپۆل', 'إضافة قسم فرعي'),
  editSubcategory('Edit subcategory', 'دەستکاریکردنی ژێرپۆل', 'تعديل القسم الفرعي'),
  nameIn('Name ({n})', 'ناو ({n})', 'الاسم ({n})'),
  descriptionIn('Description ({n}), optional', 'وەسف ({n})، ئارەزوومەندانە', 'الوصف ({n})، اختياري'),
  image('Image', 'وێنە', 'الصورة'),
  chooseImage('Choose image', 'هەڵبژاردنی وێنە', 'اختيار صورة'),
  removeImage('Remove image', 'لابردنی وێنە', 'إزالة الصورة'),
  imageHelp('JPEG, PNG or WebP, up to 2 MB. It is uploaded when you save.', 'JPEG، PNG یان WebP، تا 2 مێگابایت. کاتی پاشەکەوتکردن بار دەکرێت.', 'JPEG أو PNG أو WebP حتى 2 ميغابايت. يُرفع عند الحفظ.'),
  pickFailed('The image could not be read.', 'وێنەکە نەخوێنرایەوە.', 'تعذّرت قراءة الصورة.'),
  icon('Icon', 'هێما', 'الأيقونة'),
  displayOrder('Display order', 'ڕیزبەندی پیشاندان', 'ترتيب العرض'),
  displayOrderHelp('Smaller numbers come first. The arrows in the list reorder everything at once.', 'ژمارەی بچووکتر یەکەم دێت. تیرەکانی لیستەکە هەموو شتێک ڕێکدەخەن.', 'الأرقام الأصغر أولاً. أسهم القائمة تعيد ترتيب الكل دفعة واحدة.'),
  activeSwitch('Active (visible to guests)', 'چالاک (بۆ میوان دیارە)', 'مفعّل (ظاهر للزوار)'),
  activeNeedsNames('All three names are needed before it can be active.', 'پێش چالاککردن هەر سێ ناوەکە پێویستن.', 'يلزم إدخال الأسماء الثلاثة قبل التفعيل.'),
  archive('Archive', 'ئەرشیڤکردن', 'أرشفة'),
  restore('Restore', 'گەڕاندنەوە', 'استعادة'),
  moveUp('Move up', 'بەرزکردنەوە', 'نقل للأعلى'),
  moveDown('Move down', 'دابەزاندن', 'نقل للأسفل'),
  reorderHint('To reorder, clear the search and filters first.', 'بۆ ڕیزکردنەوە، سەرەتا گەڕان و پاڵاوتنەکان پاک بکەرەوە.', 'لإعادة الترتيب أزل البحث والتصفية أولاً.'),
  noCategories('No categories found', 'هیچ پۆلێک نەدۆزرایەوە', 'لا توجد أقسام'),
  noCategoriesSub('Create one, or run the seed command on the server.', 'یەکێک دروست بکە، یان فەرمانی seed لەسەر سێرڤەر کار پێبکە.', 'أنشئ قسماً أو شغّل أمر seed على الخادم.'),
  noSubcategories('No subcategories yet', 'هێشتا هیچ ژێرپۆلێک نییە', 'لا توجد أقسام فرعية بعد'),
  visibleToGuests('Visible to guests', 'بۆ میوان دیارە', 'ظاهر للزوار'),
  hiddenFromGuests('Hidden from guests', 'بۆ میوان شاراوەیە', 'مخفي عن الزوار'),
  hiddenByParent('Its category is not available, so guests cannot see it.', 'پۆلەکەی بەردەست نییە، بۆیە میوان نایبینێت.', 'قسمه الرئيسي غير متاح، لذلك لا يراه الزوار.'),
  identifier('Identifier', 'ناسێنەر', 'المعرّف'),
  subcategoryCount('{n} subcategories', '{n} ژێرپۆل', '{n} أقسام فرعية'),
  deactivateQ('Hide from guests?', 'لە میوان بشاردرێتەوە؟', 'إخفاؤه عن الزوار؟'),
  deactivateCategorySub('Guests will no longer see this category or any of its subcategories. Each subcategory keeps its own setting.', 'میوان ئیتر ئەم پۆلە و ژێرپۆلەکانی نابینێت. هەر ژێرپۆلێک ڕێکخستنی خۆی دەپارێزێت.', 'لن يرى الزوار هذا القسم ولا أقسامه الفرعية. يحتفظ كل قسم فرعي بإعداده.'),
  deactivateSubSub('Guests will no longer see this subcategory.', 'میوان ئیتر ئەم ژێرپۆلە نابینێت.', 'لن يرى الزوار هذا القسم الفرعي.'),
  activateQ('Show to guests?', 'بۆ میوان پیشان بدرێت؟', 'إظهاره للزوار؟'),
  activateCategorySub('Guests will see this category. Subcategories that were switched off stay off.', 'میوان ئەم پۆلە دەبینێت. ئەو ژێرپۆلانەی کوژێنرابوونەوە هەر دەمێننەوە کوژاوە.', 'سيرى الزوار هذا القسم. تبقى الأقسام الفرعية المعطّلة معطّلة.'),
  activateSub('Guests will see this subcategory if its category is available.', 'میوان ئەم ژێرپۆلە دەبینێت ئەگەر پۆلەکەی بەردەست بێت.', 'سيراه الزوار إذا كان قسمه الرئيسي متاحاً.'),
  archiveQ('Archive this item?', 'ئەم بڕگەیە ئەرشیڤ بکرێت؟', 'أرشفة هذا العنصر؟'),
  archiveSub('Guests will no longer see it. Nothing is deleted, and you can restore it later.', 'میوان ئیتر نایبینێت. هیچ شتێک ناسڕدرێتەوە و دەتوانیت دواتر بیگەڕێنیتەوە.', 'لن يراه الزوار. لا يُحذف شيء ويمكنك استعادته لاحقاً.'),
  restoreQ('Restore this item?', 'ئەم بڕگەیە بگەڕێندرێتەوە؟', 'استعادة هذا العنصر؟'),
  restoreSub('It returns with the settings it had before.', 'بە هەمان ڕێکخستنی پێشووی دەگەڕێتەوە.', 'يعود بالإعدادات التي كانت له.'),
  createdOk('Created.', 'دروستکرا.', 'تم الإنشاء.'),
  doneOk('Done.', 'ئەنجامدرا.', 'تم.'),
  nameTaken('This name is already used.', 'ئەم ناوە پێشتر بەکارهاتووە.', 'هذا الاسم مستخدم مسبقاً.'),
  requiredToActivate('Required before activating.', 'پێش چالاککردن پێویستە.', 'مطلوب قبل التفعيل.'),
  imageTooLarge('The image is too large.', 'وێنەکە زۆر گەورەیە.', 'الصورة كبيرة جداً.'),
  imageInvalid('This file is not a readable image.', 'ئەم فایلە وێنەیەکی خوێنراو نییە.', 'هذا الملف ليس صورة قابلة للقراءة.'),
  imageUnsupported('Use a JPEG, PNG or WebP image.', 'وێنەی JPEG، PNG یان WebP بەکاربهێنە.', 'استخدم صورة JPEG أو PNG أو WebP.'),
  imageDimensions('The image dimensions are not allowed.', 'ئەندازەی وێنەکە ڕێگەپێدراو نییە.', 'أبعاد الصورة غير مسموحة.'),
  archivedEdit('Restore it before editing.', 'پێش دەستکاریکردن بیگەڕێنەرەوە.', 'استعده قبل التعديل.'),
  parentArchived('Its category is archived. Restore the category first.', 'پۆلەکەی ئەرشیڤکراوە. سەرەتا پۆلەکە بگەڕێنەرەوە.', 'قسمه الرئيسي مؤرشف. استعد القسم أولاً.'),
  catalogConflict('Something changed in the meantime. Reload and try again.', 'لەو ماوەیەدا شتێک گۆڕا. دووبارە بار بکە و هەوڵ بدەرەوە.', 'تغيّر شيء في هذه الأثناء. أعد التحميل وحاول مجدداً.'),
  actionStatusChanged('Visibility changed', 'دیاربوون گۆڕدرا', 'تغيير الظهور'),
  actionArchived('Archived', 'ئەرشیڤکرا', 'أُرشف'),
  actionRestored('Restored', 'گەڕێندرایەوە', 'استُعيد'),
  actionReordered('Reordered', 'ڕیزکرایەوە', 'أُعيد ترتيبه'),

  // Artisan applications
  accountTypeTitle('Choose your account type', 'جۆری هەژمارەکەت هەڵبژێرە', 'اختر نوع حسابك'),
  accountTypeSub('You can always apply to become an Artisan later.', 'دەتوانیت هەمیشە دواتر داوای بوون بە دەستکار بکەیت.', 'يمكنك التقدّم لتصبح أُسْطَة في أي وقت لاحقاً.'),
  customerCardSub('Browse and buy handmade products from makers in Erbil.', 'بەرهەمی دەستکرد لە دروستکەرانی هەولێر ببینە و بکڕە.', 'تصفّح واشترِ منتجات يدوية من صنّاع أربيل.'),
  artisanCardSub('Sell what you make. Tell us about your work and choose your specialties; we review every application.', 'ئەوەی دروستی دەکەیت بفرۆشە. باسی کارەکانت بکە و پسپۆڕییەکانت هەڵبژێرە؛ هەموو داواکارییەک پشکنین دەکەین.', 'بِع ما تصنعه. حدّثنا عن عملك واختر تخصصاتك؛ نراجع كل طلب.'),
  becomeArtisan('Become an Artisan', 'ببە بە دەستکار', 'تقدّم لتصبح أُسْطَة'),
  becomeArtisanSub('Apply to sell your handmade work on Dastkar.', 'داوا بکە بەرهەمی دەستکردت لە دەستکار بفرۆشیت.', 'تقدّم لبيع أعمالك اليدوية على دستكار.'),
  accountThenApply('First we create your account, then you tell us about your work.', 'سەرەتا هەژمارەکەت دروست دەکەین، پاشان باسی کارەکانت دەکەیت.', 'ننشئ حسابك أولاً، ثم تحدّثنا عن عملك.'),
  continueLabel('Continue', 'بەردەوامبە', 'متابعة'),
  stepOf('Step {n}', 'هەنگاو {n}', 'الخطوة {n}'),
  stepPersonal('Personal details', 'زانیاری کەسی', 'البيانات الشخصية'),
  stepBusiness('Your business', 'کارەکەت', 'نشاطك التجاري'),
  stepSpecialties('Specialties', 'پسپۆڕییەکان', 'التخصصات'),
  stepLocation('Location and contact', 'شوێن و پەیوەندی', 'الموقع والتواصل'),
  stepReview('Review and submit', 'پێداچوونەوە و ناردن', 'المراجعة والإرسال'),
  personalNote('We use the details of your account. Your personal phone number stays private.', 'زانیارییەکانی هەژمارەکەت بەکاردەهێنین. ژمارەی مۆبایلی کەسیت نهێنی دەمێنێتەوە.', 'نستخدم بيانات حسابك. يبقى رقم هاتفك الشخصي خاصاً.'),
  businessName('Business or shop name', 'ناوی کار یان دوکان', 'اسم النشاط أو المتجر'),
  businessDescription('About your business', 'دەربارەی کارەکەت', 'نبذة عن نشاطك'),
  businessLogo('Logo or profile picture (optional)', 'لۆگۆ یان وێنەی پرۆفایل (ئارەزوومەندانە)', 'الشعار أو صورة الملف (اختياري)'),
  businessCover('Cover picture (optional)', 'وێنەی بەرگ (ئارەزوومەندانە)', 'صورة الغلاف (اختياري)'),
  yearsExperience('Years of experience (optional)', 'ساڵانی ئەزموون (ئارەزوومەندانە)', 'سنوات الخبرة (اختياري)'),
  socialLinks('Social media links (optional)', 'بەستەری تۆڕە کۆمەڵایەتییەکان (ئارەزوومەندانە)', 'روابط التواصل الاجتماعي (اختياري)'),
  operatesFrom('You work from', 'لە کوێ کار دەکەیت', 'مكان العمل'),
  operatesHome('Home', 'ماڵەوە', 'المنزل'),
  operatesCommercial('A commercial place', 'شوێنێکی بازرگانی', 'مكان تجاري'),
  searchSpecialties('Search specialties', 'گەڕان بەدوای پسپۆڕییەکان', 'ابحث في التخصصات'),
  selectedCount('{n} selected', '{n} هەڵبژێردراوە', 'تم اختيار {n}'),
  specialtiesHelp('Pick every subcategory you make. You may only sell in the ones that are approved.', 'هەموو ژێرپۆلەکانی کارەکانت هەڵبژێرە. تەنها لەو پۆلانە دەتوانیت بفرۆشیت کە پەسەند دەکرێن.', 'اختر كل قسم فرعي تصنعه. لا يمكنك البيع إلا في الأقسام المعتمدة.'),
  noSpecialtiesFound('No specialties found', 'هیچ پسپۆڕییەک نەدۆزرایەوە', 'لا توجد تخصصات'),
  pickOne('Choose at least one specialty.', 'لانیکەم یەک پسپۆڕی هەڵبژێرە.', 'اختر تخصصاً واحداً على الأقل.'),
  specialtyUnavailable('A chosen specialty is no longer available.', 'یەکێک لە پسپۆڕییە هەڵبژێردراوەکان چیتر بەردەست نییە.', 'أحد التخصصات المختارة لم يعد متاحاً.'),
  city('City', 'شار', 'المدينة'),
  district('District or neighborhood', 'ناوچە یان گەڕەک', 'المنطقة أو الحي'),
  addressDetail('Business or pickup address (private)', 'ناونیشانی کار یان وەرگرتن (نهێنی)', 'عنوان النشاط أو الاستلام (خاص)'),
  addressPrivate('The exact address is never shown to customers.', 'ناونیشانی تەواو هەرگیز بە کڕیاران نیشان نادرێت.', 'لا يظهر العنوان الدقيق للزبائن أبداً.'),
  publicPhone('Public business phone number', 'ژمارەی مۆبایلی گشتیی کار', 'رقم هاتف النشاط العام'),
  phoneConsent('I understand this number will be shown to customers.', 'تێدەگەم ئەم ژمارەیە بە کڕیاران نیشان دەدرێت.', 'أفهم أن هذا الرقم سيظهر للزبائن.'),
  offersDelivery('I can deliver', 'دەتوانم بگەیەنم', 'أستطيع التوصيل'),
  offersPickup('Customers can pick up', 'کڕیار دەتوانێت خۆی وەریبگرێت', 'يمكن للزبون الاستلام'),
  acceptsCustom('I accept custom orders', 'داواکاریی تایبەت وەردەگرم', 'أقبل الطلبات المخصصة'),
  portfolio('Photos of previous work (optional)', 'وێنەی کارە پێشووەکان (ئارەزوومەندانە)', 'صور من أعمال سابقة (اختياري)'),
  portfolioHelp('Only you and the reviewers can see them. Images only.', 'تەنها تۆ و پشکنەران دەیانبینن. تەنها وێنە.', 'لا يراها إلا أنت والمراجعون. صور فقط.'),
  addPhoto('Add a photo', 'وێنەیەک زیاد بکە', 'أضف صورة'),
  portfolioFull('The portfolio is full.', 'پۆرتفۆلیۆکە پڕە.', 'المعرض ممتلئ.'),
  termsAccept('I accept the Artisan terms (draft).', 'مەرجەکانی دەستکار (ڕەشنووس) قبوڵ دەکەم.', 'أقبل شروط الأُسْطَة (مسودة).'),
  termsDraftNote('These terms are a draft and have not been legally reviewed.', 'ئەم مەرجانە ڕەشنووسن و لە ڕووی یاساییەوە پێداچوونەوەیان بۆ نەکراوە.', 'هذه الشروط مسودة ولم تُراجع قانونياً.'),
  saveDraft('Save draft', 'پاشەکەوتکردنی ڕەشنووس', 'حفظ المسودة'),
  draftSaved('Draft saved.', 'ڕەشنووس پاشەکەوتکرا.', 'تم حفظ المسودة.'),
  submitApplication('Submit application', 'ناردنی داواکاری', 'إرسال الطلب'),
  reviewSummary('Check your application', 'داواکارییەکەت بپشکنە', 'راجع طلبك'),
  edit2('Change', 'گۆڕین', 'تعديل'),
  applicationStatus('Application status', 'دۆخی داواکاری', 'حالة الطلب'),
  statusDraft('Draft', 'ڕەشنووس', 'مسودة'),
  statusPending('Waiting for review', 'چاوەڕێی پێداچوونەوەیە', 'بانتظار المراجعة'),
  statusChanges('Changes requested', 'گۆڕانکاری داواکراوە', 'مطلوب تعديلات'),
  statusApproved('Approved', 'پەسەندکراو', 'معتمد'),
  statusRejected('Not approved', 'پەسەند نەکرا', 'غير معتمد'),
  statusWithdrawn('Withdrawn', 'کشێندراوەتەوە', 'مسحوب'),
  reviewerMessage('Message from the reviewers', 'نامەی پشکنەران', 'رسالة المراجعين'),
  history('History', 'مێژوو', 'السجل'),
  withdrawApplication('Withdraw application', 'کشانەوەی داواکاری', 'سحب الطلب'),
  withdrawQuestion('Withdraw this application?', 'ئەم داواکارییە بکشێنرێتەوە؟', 'سحب هذا الطلب؟'),
  withdrawSub('It will no longer be reviewed. You can apply again later.', 'چیتر پشکنین ناکرێت. دەتوانیت دواتر دووبارە داوا بکەیت.', 'لن تتم مراجعته. يمكنك التقدّم مجدداً لاحقاً.'),
  editResubmit('Edit and resubmit', 'دەستکاری و ناردنەوە', 'تعديل وإعادة الإرسال'),
  submittedTitle('Application submitted', 'داواکاری نێردرا', 'تم إرسال الطلب'),
  submittedSub('We will review it and tell you the result here.', 'پێداچوونەوەی بۆ دەکەین و ئەنجامەکە لێرە پێت دەڵێین.', 'سنراجعه ونخبرك بالنتيجة هنا.'),
  resumeApplication('Resume your application', 'بەردەوامبە لە داواکارییەکەت', 'تابع طلبك'),
  applyAgain('Apply again', 'دووبارە داوا بکە', 'تقدّم مجدداً'),
  newDecision('You have a new decision on your application.', 'بڕیارێکی نوێت هەیە لەسەر داواکارییەکەت.', 'لديك قرار جديد بخصوص طلبك.'),
  alreadyApproved('This account is already approved.', 'ئەم هەژمارە پێشتر پەسەندکراوە.', 'هذا الحساب معتمد مسبقاً.'),
  mySpecialties('My specialties', 'پسپۆڕییەکانم', 'تخصصاتي'),
  approvedSpecialties('Approved', 'پەسەندکراو', 'المعتمدة'),
  pendingRequests('Waiting for review', 'چاوەڕێی پێداچوونەوەن', 'بانتظار المراجعة'),
  rejectedRequests('Not approved', 'پەسەند نەکراون', 'غير معتمدة'),
  unavailableNow('Unavailable now', 'ئێستا بەردەست نییە', 'غير متاح حالياً'),
  requestMore('Request additional specialties', 'داوای پسپۆڕیی زیاتر بکە', 'اطلب تخصصات إضافية'),
  requestSent('Request sent.', 'داواکارییەکە نێردرا.', 'تم إرسال الطلب.'),
  requestExists('This request is already waiting.', 'ئەم داواکارییە پێشتر نێردراوە.', 'هذا الطلب قيد المراجعة بالفعل.'),
  nothingToRequest('There are no more specialties to request.', 'هیچ پسپۆڕییەکی تر نەماوە بۆ داواکردن.', 'لا توجد تخصصات أخرى لطلبها.'),
  sellingRestricted('Selling is restricted on your account.', 'فرۆشتن لە هەژمارەکەتدا سنووردارە.', 'البيع مقيّد على حسابك.'),
  onboardingTitle('Finish your Artisan setup', 'ڕێکخستنی دەستکارییەکەت تەواو بکە', 'أكمل إعداد حسابك كأُسْطَة'),
  onboardingSub('Your account has the Artisan role, but it has no approved business profile and specialties yet. Apply to finish.', 'هەژمارەکەت ڕۆڵی دەستکاری هەیە، بەڵام هێشتا پڕۆفایلی کار و پسپۆڕیی پەسەندکراوی نییە. داوا بکە بۆ تەواوکردن.', 'حسابك يملك دور الأُسْطَة لكن دون ملف نشاط ولا تخصصات معتمدة بعد. تقدّم لإكمال ذلك.'),
  businessApproved('Your business profile is approved.', 'پڕۆفایلی کارەکەت پەسەندکراوە.', 'تم اعتماد ملف نشاطك.'),
  manageApplications('Artisan Applications', 'داواکارییەکانی دەستکاران', 'طلبات الأُسْطَوات'),
  specialtyRequestsTitle('Specialty requests', 'داواکاریی پسپۆڕییەکان', 'طلبات التخصصات'),
  totalLabel('Total', 'کۆی گشتی', 'الإجمالي'),
  pendingLabel('Waiting', 'چاوەڕێکراو', 'بانتظار'),
  applicantLabel('Applicant', 'داواکار', 'المتقدّم'),
  submittedOn('Submitted', 'نێردراوە', 'أُرسل'),
  sortNewest('Newest first', 'نوێترین سەرەتا', 'الأحدث أولاً'),
  sortOldest('Oldest first', 'کۆنترین سەرەتا', 'الأقدم أولاً'),
  noApplications('No applications found', 'هیچ داواکارییەک نەدۆزرایەوە', 'لا توجد طلبات'),
  noRequests('No requests found', 'هیچ داواکارییەک نەدۆزرایەوە', 'لا توجد طلبات'),
  contactInfo('Applicant contact', 'پەیوەندیی داواکار', 'بيانات تواصل المتقدّم'),
  approve('Approve', 'پەسەندکردن', 'اعتماد'),
  reject('Reject', 'ڕەتکردنەوە', 'رفض'),
  requestChanges('Request changes', 'داواکردنی گۆڕانکاری', 'طلب تعديلات'),
  messageToApplicant('Message to the applicant', 'نامە بۆ داواکار', 'رسالة للمتقدّم'),
  privateNote('Private note (reviewers only)', 'تێبینیی نهێنی (تەنها پشکنەران)', 'ملاحظة خاصة (للمراجعين فقط)'),
  addNote('Add note', 'زیادکردنی تێبینی', 'إضافة ملاحظة'),
  approveQuestion('Approve this application?', 'ئەم داواکارییە پەسەند بکرێت؟', 'اعتماد هذا الطلب؟'),
  approveSub('The account becomes an Artisan with the approved specialties only.', 'هەژمارەکە دەبێتە دەستکار تەنها بە پسپۆڕییە پەسەندکراوەکان.', 'يصبح الحساب أُسْطَة بالتخصصات المعتمدة فقط.'),
  approveSpecialty('Approve this specialty', 'ئەم پسپۆڕییە پەسەند بکە', 'اعتماد هذا التخصص'),
  specialtyReason('Reason (shown to the applicant)', 'هۆکار (بە داواکار نیشان دەدرێت)', 'السبب (يظهر للمتقدّم)'),
  reasonRequired('Write a message for the applicant.', 'نامەیەک بۆ داواکار بنووسە.', 'اكتب رسالة للمتقدّم.'),
  decisionSaved('Decision saved.', 'بڕیارەکە پاشەکەوتکرا.', 'تم حفظ القرار.'),
  actionReview('Application decision', 'بڕیاری داواکاری', 'قرار الطلب'),
  actionSpecialty('Specialty request decision', 'بڕیاری داواکاریی پسپۆڕی', 'قرار طلب التخصص'),
  actionApproved('Approved', 'پەسەندکرا', 'اعتماد'),
  actionRejected('Rejected', 'ڕەتکرایەوە', 'رفض'),
  actionChanges('Changes requested', 'گۆڕانکاری داواکرا', 'طلب تعديلات'),
  actionRestricted('Selling restricted', 'فرۆشتن سنووردار کرا', 'تقييد البيع'),
  actionSellingRestored('Selling restored', 'فرۆشتن گەڕایەوە', 'استعادة البيع'),
  actionSubmitted('Submitted', 'نێردرا', 'أُرسل'),
  actionResubmitted('Resubmitted', 'دووبارە نێردرا', 'أُعيد إرساله'),
  actionWithdrawn('Withdrawn', 'کشێندرایەوە', 'سُحب'),
  actionNote('Private note', 'تێبینیی نهێنی', 'ملاحظة خاصة'),
  leaveTitle('Leave without saving?', 'بەبێ پاشەکەوتکردن دەرچیت؟', 'المغادرة دون حفظ؟'),
  leaveText('You have changes that are not saved yet.', 'گۆڕانکاریت هەیە کە هێشتا پاشەکەوت نەکراون.', 'لديك تغييرات لم تُحفظ بعد.'),
  leaveSave('Save draft and leave', 'پاشەکەوتکردن و دەرچوون', 'حفظ المسودة والمغادرة'),
  leaveDiscard('Discard changes', 'هەڵوەشاندنەوەی گۆڕانکارییەکان', 'تجاهل التغييرات'),
  leaveKeep('Keep editing', 'بەردەوامبە لە دەستکاری', 'متابعة التعديل'),
  saveFailedKeep('Your draft could not be saved. What you typed is still here.', 'ڕەشنووسەکە پاشەکەوت نەکرا. ئەوەی نووسیوتە هێشتا لێرەیە.', 'تعذّر حفظ المسودة. ما كتبته ما زال هنا.'),
  reuseNote('Your earlier business details are filled in. Check them and accept the terms again.', 'وردەکارییەکانی پێشووی بازرگانییەکەت پڕکراونەتەوە. بیانپشکنە و دووبارە مەرجەکان قبوڵ بکە.', 'تم ملء تفاصيل نشاطك السابقة. راجعها واقبل الشروط مجدداً.'),
  earlierApplications('Earlier applications', 'داواکارییە پێشووەکان', 'الطلبات السابقة'),
  sellingStatus('Selling status', 'دۆخی فرۆشتن', 'حالة البيع'),
  eligibleYes('Eligible to publish', 'دەتوانێت بڵاوکردنەوە بکات', 'مؤهّل للنشر'),
  eligibleNo('Not eligible to publish', 'ناتوانێت بڵاوکردنەوە بکات', 'غير مؤهّل للنشر'),
  whyInactive('The account is suspended.', 'هەژمارەکە ڕاگیراوە.', 'الحساب موقوف.'),
  whyNotArtisan('The account does not have the Artisan role.', 'هەژمارەکە ڕۆڵی دەستکاری نییە.', 'الحساب بلا دور أُسْطَة.'),
  whyNoProfile('There is no approved business profile.', 'پرۆفایلی بازرگانیی پەسەندکراو نییە.', 'لا يوجد ملف نشاط معتمد.'),
  whyNoSpecialty('No approved specialty is available now.', 'ئێستا هیچ پسپۆڕییەکی پەسەندکراو بەردەست نییە.', 'لا يوجد تخصص معتمد متاح الآن.'),
  restrictSelling('Restrict selling', 'سنووردارکردنی فرۆشتن', 'تقييد البيع'),
  restoreSelling('Restore selling', 'گەڕاندنەوەی فرۆشتن', 'استعادة البيع'),
  restrictReason('Reason (shown to the Artisan)', 'هۆکار (بە دەستکار نیشان دەدرێت)', 'السبب (يظهر للأُسْطَة)'),
  restrictSub('They stay signed in and keep every Customer function, but cannot publish until selling is restored. They are notified.', 'لە هەژمارەکەیدا دەمێنێتەوە و هەموو کارەکانی کڕیار بەردەستن، بەڵام تا گەڕاندنەوە ناتوانێت بڵاو بکاتەوە. ئاگادار دەکرێتەوە.', 'يبقى مسجّلاً ويحتفظ بكل وظائف الزبون، لكنه لا ينشر حتى تُستعاد صلاحية البيع. سيتم إشعاره.'),
  restoreQuestion('Restore selling for this Artisan?', 'فرۆشتن بۆ ئەم دەستکارە بگەڕێنرێتەوە؟', 'استعادة البيع لهذا الأُسْطَة؟'),
  restoreSellingSub('This only lifts the restriction. An active account and an approved, available specialty are still required.', 'ئەمە تەنها سنوورەکە لادەبات. هەژماری چالاک و پسپۆڕییەکی پەسەندکراو و بەردەست هێشتا پێویستن.', 'هذا يرفع التقييد فقط. ما زال الحساب النشط وتخصص معتمد ومتاح مطلوبين.'),
  restrictionHistory('Restriction history', 'مێژووی سنووردارکردن', 'سجل التقييد'),
  shopDirectory('Artisans', 'دەستکارەکان', 'الأُسْطَوات'),
  shopDirectorySub('Browse approved Artisan shops', 'گەڕان لە دوکانی دەستکارە پەسەندکراوەکان', 'تصفّح محلات الأُسْطَوات المعتمدين'),
  shopsEmpty('No shops found', 'هیچ دوکانێک نەدۆزرایەوە', 'لم يتم العثور على محلات'),
  cityFilter('City or neighborhood', 'شار یان گەڕەک', 'المدينة أو الحي'),
  shopView('View public shop', 'بینینی دوکانی گشتی', 'عرض المحل العام'),
  shopEditProfile('Edit shop profile', 'دەستکاریی پرۆفایلی دوکان', 'تعديل ملف المحل'),
  shopManagePortfolio('Manage portfolio', 'بەڕێوەبردنی پۆرتفۆلیۆ', 'إدارة معرض الأعمال'),
  shopContact('Contact and location', 'پەیوەندی و شوێن', 'التواصل والموقع'),
  shopHours('Working hours', 'کاتژمێرەکانی کار', 'ساعات العمل'),
  shopDelivery('Delivery and pickup', 'گەیاندن و وەرگرتن', 'التوصيل والاستلام'),
  shopPolicies('Business policies', 'سیاسەتەکانی کار', 'سياسات العمل'),
  shopAvailability('Vacation mode and availability', 'دۆخی پشوو و بەردەستبوون', 'وضع الإجازة والتوفر'),
  completenessLabel('Profile completeness', 'تەواوبوونی پرۆفایل', 'اكتمال الملف'),
  shopHiddenNow('Your shop is not visible to the public right now.', 'دوکانەکەت ئێستا بۆ گشتی دیار نییە.', 'محلك غير ظاهر للعامة حالياً.'),
  shopVisibleNow('Your shop is visible to the public.', 'دوکانەکەت بۆ گشتی دیارە.', 'محلك ظاهر للعامة.'),
  stateOpen('Open for business', 'کراوەیە بۆ کار', 'مفتوح للعمل'),
  stateClosed('Temporarily closed', 'بە کاتی داخراوە', 'مغلق مؤقتاً'),
  stateVacation('On vacation', 'لە پشوودایە', 'في إجازة'),
  stateRestricted('Selling restricted', 'فرۆشتن سنووردارە', 'البيع مقيّد'),
  byArrangement('By arrangement (appointment only)', 'بە ڕێککەوتن (تەنها بە بەڵێن)', 'بالاتفاق (بموعد فقط)'),
  closedDay('Closed', 'داخراوە', 'مغلق'),
  addInterval('Add hours', 'زیادکردنی کات', 'إضافة وقت'),
  opensAt('Opens', 'دەکرێتەوە', 'يفتح'),
  closesAt('Closes', 'دادەخرێت', 'يغلق'),
  dayMon('Monday', 'دووشەممە', 'الاثنين'),
  dayTue('Tuesday', 'سێشەممە', 'الثلاثاء'),
  dayWed('Wednesday', 'چوارشەممە', 'الأربعاء'),
  dayThu('Thursday', 'پێنجشەممە', 'الخميس'),
  dayFri('Friday', 'هەینی', 'الجمعة'),
  daySat('Saturday', 'شەممە', 'السبت'),
  daySun('Sunday', 'یەکشەممە', 'الأحد'),
  shopBio('About the Artisan', 'دەربارەی دەستکار', 'نبذة عن الأُسْطَة'),
  publicAddressTitle('Show my exact address publicly', 'ناونیشانی ورد بە گشتی نیشان بدە', 'إظهار عنواني الدقيق للعامة'),
  publicAddressWarn('Everyone, including guests, will see this address. Do not use your home address unless you want customers to find it.', 'هەموو کەسێک، میوانیش، ئەم ناونیشانە دەبینێت. ناونیشانی ماڵەوەت بەکار مەهێنە مەگەر دەتەوێت کڕیاران بیدۆزنەوە.', 'سيراه الجميع بمن فيهم الزوار. لا تستخدم عنوان منزلك إلا إذا أردت أن يجده الزبائن.'),
  publicAddressQuestion('Make this address public?', 'ئەم ناونیشانە گشتی بکرێت؟', 'جعل هذا العنوان عاماً؟'),
  phoneChangeConfirm('I confirm the new number will be shown publicly to customers.', 'پشتڕاستی دەکەمەوە ژمارە نوێیەکە بە گشتی بۆ کڕیاران نیشان دەدرێت.', 'أؤكد أن الرقم الجديد سيظهر علناً للزبائن.'),
  serviceAreas('Cities or areas you serve (separate with commas)', 'ئەو شار و ناوچانەی خزمەتیان دەکەیت (بە فاریزە جیایان بکەرەوە)', 'المدن أو المناطق التي تخدمها (افصل بفواصل)'),
  deliveryInfo('Delivery information', 'زانیاریی گەیاندن', 'معلومات التوصيل'),
  pickupInstructions('Pickup instructions (public only if your exact address is public)', 'ڕێنماییی وەرگرتن (تەنها ئەگەر ناونیشانی ورد گشتی بێت)', 'تعليمات الاستلام (عامة فقط إذا كان عنوانك الدقيق عاماً)'),
  preparationInfo('Preparation time', 'ماوەی ئامادەکردن', 'مدة التحضير'),
  policyPreparation('Preparation expectations', 'چاوەڕوانیی ئامادەکردن', 'توقعات التحضير'),
  policyCustom('Custom orders', 'داواکاریی تایبەت', 'الطلبات الخاصة'),
  policyCancellation('Cancellation', 'هەڵوەشاندنەوە', 'الإلغاء'),
  policyReturns('Returns and exchanges', 'گەڕاندنەوە و گۆڕینەوە', 'الإرجاع والاستبدال'),
  policyDelivery('Delivery and pickup arrangements', 'ڕێککەوتنی گەیاندن و وەرگرتن', 'ترتيبات التوصيل والاستلام'),
  policiesNote('These are your own policies. They are not terms approved by Dastkar and not legal advice.', 'ئەمانە سیاسەتی خۆتن. مەرجی پەسەندکراوی دەستکار نین و ڕاوێژی یاسایی نین.', 'هذه سياساتك الخاصة. ليست شروطاً معتمدة من منصة دستكار ولا استشارة قانونية.'),
  policiesPublicNote('Set by the Artisan, not by Dastkar.', 'لەلایەن دەستکارەوە دانراوە، نەک دەستکار.', 'وضعها الأُسْطَة، وليست من المنصة.'),
  vacationFrom('From (optional)', 'لە (ئارەزوومەندانە)', 'من (اختياري)'),
  vacationTo('Until (optional)', 'هەتا (ئارەزوومەندانە)', 'حتى (اختياري)'),
  availabilityMessage('Message for customers (optional)', 'نامە بۆ کڕیاران (ئارەزوومەندانە)', 'رسالة للزبائن (اختيارية)'),
  restrictedNoOverride('An administrator has restricted selling. Changing availability does not lift it.', 'بەڕێوەبەرێک فرۆشتنی سنووردار کردووە. گۆڕینی بەردەستبوون لایناباتەوە.', 'قيّد مسؤول البيع. تغيير التوفر لا يرفع التقييد.'),
  pickApplicationPicture('Use a picture from my application', 'وێنەیەک لە داواکارییەکەم بەکاربێنە', 'استخدام صورة من طلبي'),
  makePublicQuestion('Make this picture public?', 'ئەم وێنەیە گشتی بکرێت؟', 'جعل هذه الصورة عامة؟'),
  makePublicText('A public copy is created. Your private application picture stays private and unchanged.', 'لەبەرگیراوەیەکی گشتی دروست دەکرێت. وێنە نهێنییەکەی داواکاریت وەک خۆی دەمێنێتەوە.', 'تُنشأ نسخة عامة. تبقى صورة طلبك الخاصة خاصة ودون تغيير.'),
  makePublic('Make public', 'گشتی بکە', 'جعلها عامة'),
  captionLabel('Caption (optional)', 'وەسف (ئارەزوومەندانە)', 'وصف (اختياري)'),
  hidePicture('Hide', 'شاردنەوە', 'إخفاء'),
  showPicture('Show', 'نیشاندان', 'إظهار'),
  portfolioEmpty('No pictures yet', 'هێشتا وێنە نییە', 'لا توجد صور بعد'),
  productsTitle('Products', 'بەرهەمەکان', 'المنتجات'),
  productsEmpty('No products yet. Products will appear here soon.', 'هێشتا بەرهەم نییە. بەم زووانە لێرە دەردەکەون.', 'لا توجد منتجات بعد. ستظهر هنا قريباً.'),
  shopLink('Shop link', 'بەستەری دوکان', 'رابط المحل'),
  openNowSchedule('Open now by schedule', 'ئێستا بەپێی خشتە کراوەیە', 'مفتوح الآن حسب الجدول'),
  outsideHoursNow('Outside working hours now', 'ئێستا لە دەرەوەی کاتی کارە', 'خارج ساعات العمل الآن'),
  shopPublicVisible('Visible to the public', 'بۆ گشتی دیارە', 'ظاهر للعامة'),
  shopPublicHidden('Hidden from the public', 'لە گشتی شاراوەیە', 'مخفي عن العامة'),
  deliveryOffered('Delivery offered', 'گەیاندن هەیە', 'التوصيل متاح'),
  pickupOffered('Pickup offered', 'وەرگرتن هەیە', 'الاستلام متاح'),
  customOffered('Custom orders accepted', 'داواکاریی تایبەت وەردەگیرێت', 'تُقبل الطلبات الخاصة'),
  errConsent('Please confirm that the number will be shown publicly to customers.', 'تکایە پشتڕاست بکەرەوە ژمارەکە بە گشتی بۆ کڕیاران نیشان دەدرێت.', 'يرجى تأكيد أن الرقم سيظهر علناً للزبائن.'),
  errConfirm('Please confirm this action.', 'تکایە ئەم کارە پشتڕاست بکەرەوە.', 'يرجى تأكيد هذا الإجراء.'),
  errHours('Check the working hours: opening must be before closing, and intervals must not overlap.', 'کاتژمێرەکانی کار بپشکنە: کردنەوە دەبێت پێش داخستن بێت و بەشەکان دەبێت یەک نەگرنەوە.', 'تحقق من ساعات العمل: يجب أن يسبق الفتح الإغلاق ولا تتداخل الفترات.'),
  errDates('Check the dates: the end cannot be before the start or in the past.', 'بەروارەکان بپشکنە: کۆتایی نابێت پێش دەستپێک یان لە ڕابردوودا بێت.', 'تحقق من التواريخ: لا يمكن أن تسبق النهاية البداية أو تكون في الماضي.'),
  clear('Clear', 'پاککردنەوە', 'مسح'),
  approvedArtisanTag('Approved Artisan', 'دەستکاری پەسەندکراو', 'أُسْطَة معتمد'),
  server('Server', 'سێرڤەر', 'الخادم');

  const T(this.en, this.ckb, this.ar);

  final String en;
  final String ckb;
  final String ar;

  String text(AppLanguage language) => switch (language) {
    AppLanguage.en => en,
    AppLanguage.ckb => ckb,
    AppLanguage.ar => ar,
  };
}

/// Keeps numbers, phone numbers and dates left to right inside RTL text.
String ltr(String value) => '\u2066$value\u2069';

extension Translate on BuildContext {
  AppLanguage get appLanguage =>
      AppLanguage.fromCode(Localizations.localeOf(this).languageCode);

  /// The text for [key]; `{n}` is replaced by [n], kept left to right.
  String tr(T key, [Object? n]) {
    final value = key.text(appLanguage);
    return n == null ? value : value.replaceAll('{n}', ltr('$n'));
  }
}

/// Flutter ships no Sorani strings and treats `ckb` as left to right, so its
/// built-in widgets borrow the Arabic ones, which are right to left.
class _SoraniFallback<D> extends LocalizationsDelegate<D> {
  const _SoraniFallback(this.inner);

  final LocalizationsDelegate<dynamic> inner;

  @override
  Type get type => inner.type;

  @override
  bool isSupported(Locale locale) => locale.languageCode == 'ckb';

  @override
  Future<D> load(Locale locale) async =>
      await inner.load(const Locale('ar')) as D;

  @override
  bool shouldReload(_SoraniFallback<D> old) => false;
}

final List<LocalizationsDelegate<dynamic>> appLocalizationsDelegates = [
  for (final delegate in GlobalMaterialLocalizations.delegates)
    _SoraniFallback<dynamic>(delegate),
  ...GlobalMaterialLocalizations.delegates,
];
