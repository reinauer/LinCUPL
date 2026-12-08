#pragma once

class QApplication;
class QMenu;

// Shared appearance for the editor, simulator and their dialogs.
namespace DesktopTheme {
void install(QApplication &app);
void addAppearanceMenu(QMenu *parent);
bool isDark();
}
