/// Choosing a picture from the device. A variable so tests can replace it.
library;

import 'package:image_picker/image_picker.dart';

typedef PickedImage = ({List<int> bytes, String name});

Future<PickedImage?> Function() pickImage = () async {
  final file = await ImagePicker().pickImage(source: ImageSource.gallery);
  if (file == null) return null;
  return (bytes: await file.readAsBytes(), name: file.name);
};
