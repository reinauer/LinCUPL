// SPDX-License-Identifier: BSD-2-Clause
#include "../src/gui/common/project_access.h"
#include <QCoreApplication>
#include <QDir>
#include <QFile>
#include <QTemporaryDir>
#include <cstdio>

int main(int argc, char **argv) {
    QCoreApplication app(argc, argv);
    QTemporaryDir temporary;
    if (!temporary.isValid()) return 1;
    QDir root(temporary.path());
    root.mkdir(QStringLiteral("project"));
    root.mkdir(QStringLiteral("project-other"));
    root.mkdir(QStringLiteral("outside"));
    const QString project = root.filePath(QStringLiteral("project"));
    if (!ProjectAccess::containsPath(project, project) ||
        !ProjectAccess::containsPath(project, project + QStringLiteral("/new.pld")) ||
        ProjectAccess::containsPath(project, root.filePath(QStringLiteral("project-other"))) ||
        ProjectAccess::containsPath(project, project + QStringLiteral("/../outside")) ||
        ProjectAccess::containsPath({}, project)) return 1;
    if (!QFile::link(root.filePath(QStringLiteral("outside")), project + QStringLiteral("/link"))) return 1;
    if (ProjectAccess::containsPath(project, project + QStringLiteral("/link")) ||
        ProjectAccess::containsPath(project, project + QStringLiteral("/link/new.pld"))) return 1;
    const QString file = project + QStringLiteral("/design.pld");
    if (!ProjectAccess::coversPath(file, false, file) ||
        ProjectAccess::coversPath(file, false, file + QStringLiteral("/child")) ||
        ProjectAccess::coversPath(file, false, project + QStringLiteral("/design.si")) ||
        ProjectAccess::coversPath(file, false, project) ||
        !ProjectAccess::coversPath(project, true, file) ||
        !ProjectAccess::coversPath(project, true, project + QStringLiteral("/sub/include.inc"))) return 1;
    std::puts("File-only grants, folder boundaries and symlink destinations passed");
    return 0;
}
