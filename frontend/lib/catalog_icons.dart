/// The icon keys the server accepts (`catalog.models.ICONS`) and what they look like.
library;

import 'package:material_ui/material_ui.dart';

const catalogIcons = <String, IconData>{
  'restaurant': Icons.restaurant,
  'cake': Icons.cake_outlined,
  'bakery': Icons.bakery_dining_outlined,
  'palette': Icons.palette_outlined,
  'brush': Icons.brush_outlined,
  'handyman': Icons.handyman_outlined,
  'diamond': Icons.diamond_outlined,
  'checkroom': Icons.checkroom_outlined,
  'redeem': Icons.card_giftcard_outlined,
  'category': Icons.category_outlined,
  'local_florist': Icons.local_florist_outlined,
  'home': Icons.home_outlined,
  'style': Icons.style_outlined,
  'shopping_bag': Icons.shopping_bag_outlined,
  'coffee': Icons.coffee_outlined,
  'star': Icons.star_outline,
};

IconData iconFor(String key) => catalogIcons[key] ?? Icons.category_outlined;
