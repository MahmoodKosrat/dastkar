/// Choosing a picture from the device. A variable so tests can replace it.
library;

import 'package:image_picker/image_picker.dart';

typedef PickedImage = ({List<int> bytes, String name});

Future<PickedImage?> Function() pickImage = () async {
  // Scaled and re-encoded on the device: the server takes at most 2 MB, and no HEIC (what an iPhone stores).
  final file = await ImagePicker().pickImage(source: ImageSource.gallery, maxWidth: 2048, maxHeight: 2048, imageQuality: 85);
  if (file == null) return null;
  return (bytes: await file.readAsBytes(), name: file.name);
};
