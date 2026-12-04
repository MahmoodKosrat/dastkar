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
    'This account is not available.',
    'ئەم هەژمارە بەردەست نییە.',
    'هذا الحساب غير متاح.',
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
