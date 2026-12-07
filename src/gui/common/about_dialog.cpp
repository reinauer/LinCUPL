// SPDX-License-Identifier: BSD-2-Clause
#include "about_dialog.h"

#include <QApplication>
#include <QDialogButtonBox>
#include <QDir>
#include <QFileInfo>
#include <QHBoxLayout>
#include <QLabel>
#include <QPainter>
#include <QPushButton>
#include <QToolButton>
#include <QUrl>
#include <QVBoxLayout>

AboutDialog::AboutDialog(const QString &name, const QString &icon,
                         const QString &description, const QString &features,
                         const QString &details, QWidget *parent)
    : QDialog(parent), background_(QStringLiteral(":/about/background@2x.png")) {
    setWindowTitle(tr("About %1").arg(name));
    setObjectName(QStringLiteral("aboutDialog"));
    setWindowFlag(Qt::WindowContextHelpButtonHint, false);
    setFixedWidth(600);
    setStyleSheet(QStringLiteral(
        "QDialog#aboutDialog { color: #eff7ff; }"
        "QLabel { color: #e1edf5; background: transparent; }"
        "QLabel#appName { color: #f1f7ff; font-size: 32px; font-weight: 600; }"
        "QLabel#appVersion, QLabel#license { color: #9cb8cd; font-size: 12px; }"
        "QLabel#description { color: #eff7ff; font-size: 21px; }"
        "QLabel#features { color: #b0c7d8; font-size: 14px; }"
        "QLabel#details { color: #b0c7d8; font-size: 12px; }"
        "QToolButton { color: #8be2de; border: none; padding: 5px 0; }"
        "QToolButton:hover { color: #e5ffff; }"
        "QToolButton:focus { outline: 1px solid #7bced6; }"
        "QPushButton { color: #edfaff; background: #214654;"
        " border: 1px solid #568494; border-radius: 6px;"
        " padding: 7px 22px; }"
        "QPushButton:hover { background: #2b5866; }"
        "QPushButton:pressed { background: #163541; }"
        "QPushButton:focus { border: 2px solid #8be2de; padding: 6px 21px; }"));

    auto *layout = new QVBoxLayout(this);
    layout->setContentsMargins(36, 32, 36, 24);
    layout->setSpacing(12);

    auto *heading = new QHBoxLayout;
    heading->setSpacing(18);
    auto *image = new QLabel(this);
    QPixmap appIcon(QStringLiteral(":/icons/%1-256.png").arg(icon));
    appIcon = appIcon.scaled(144, 144, Qt::KeepAspectRatio, Qt::SmoothTransformation);
    appIcon.setDevicePixelRatio(2);
    image->setPixmap(appIcon);
    image->setFixedSize(72, 72);
    heading->addWidget(image);
    auto *identity = new QVBoxLayout;
    identity->setSpacing(2);
    auto *title = new QLabel(name, this);
    title->setObjectName(QStringLiteral("appName"));
    identity->addWidget(title);
    auto *version = new QLabel(tr("Version %1").arg(QApplication::applicationVersion()), this);
    version->setObjectName(QStringLiteral("appVersion"));
    version->setTextInteractionFlags(Qt::TextSelectableByMouse);
    identity->addWidget(version);
    heading->addLayout(identity);
    heading->addStretch();
    layout->addLayout(heading);
    layout->addSpacing(20);

    auto addText = [this, layout](const QString &text, const QString &objectName) {
        auto *label = new QLabel(text, this);
        label->setObjectName(objectName);
        label->setWordWrap(true);
        label->setTextInteractionFlags(Qt::TextSelectableByMouse);
        layout->addWidget(label);
        return label;
    };
    addText(description, QStringLiteral("description"));
    addText(features, QStringLiteral("features"));
    layout->addSpacing(20);

    if (!details.isEmpty()) {
        auto *disclosure = new QToolButton(this);
        disclosure->setText(tr("Library details"));
        disclosure->setToolButtonStyle(Qt::ToolButtonTextBesideIcon);
        disclosure->setArrowType(Qt::RightArrow);
        disclosure->setCheckable(true);
        layout->addWidget(disclosure, 0, Qt::AlignLeft);
        auto *information = addText(details, QStringLiteral("details"));
        information->setTextFormat(Qt::RichText);
        information->setFixedWidth(width() - 72);
        information->setMinimumHeight(information->heightForWidth(information->width()));
        information->hide();
        connect(disclosure, &QToolButton::toggled, this,
                [this, disclosure, information](bool expanded) {
            disclosure->setArrowType(expanded ? Qt::DownArrow : Qt::RightArrow);
            information->setVisible(expanded);
            this->layout()->activate();
            adjustSize();
        });
    }

    auto *footer = new QHBoxLayout;
    const QString licenseFile = QDir(QApplication::applicationDirPath()).filePath(
        QStringLiteral("../Resources/licenses/Qt/LICENSES/LGPL-3.0-only.txt"));
    const QString licenseUrl = QFileInfo::exists(licenseFile)
        ? QUrl::fromLocalFile(licenseFile).toString()
        : QStringLiteral("https://www.qt.io/development/open-source-lgpl-obligations");
    QString licenseText = tr("LinCUPL: BSD-2-Clause<br/>"
        "Uses <a style=\"color: #8be2de\" href=\"%1\">Qt %2 (LGPLv3)</a>")
        .arg(licenseUrl.toHtmlEscaped(), QString::fromLatin1(qVersion()).toHtmlEscaped());
    const QString sourceFile = QDir(QApplication::applicationDirPath()).filePath(
        QStringLiteral("../Resources/licenses/Qt/SOURCE.md"));
    if (QFileInfo::exists(sourceFile))
        licenseText += tr(" · <a style=\"color: #8be2de\" href=\"%1\">Source</a>")
            .arg(QUrl::fromLocalFile(sourceFile).toString().toHtmlEscaped());
    auto *license = new QLabel(licenseText, this);
    license->setObjectName(QStringLiteral("license"));
    license->setOpenExternalLinks(true);
    footer->addWidget(license);
    footer->addStretch();
    auto *buttons = new QDialogButtonBox(QDialogButtonBox::Close, this);
    buttons->button(QDialogButtonBox::Close)->setDefault(true);
    connect(buttons, &QDialogButtonBox::rejected, this, &QDialog::reject);
    footer->addWidget(buttons);
    layout->addLayout(footer);
}

void AboutDialog::paintEvent(QPaintEvent *event) {
    Q_UNUSED(event);
    QPainter painter(this);
    painter.fillRect(rect(), QColor(QStringLiteral("#0d1b2c")));
    if (!background_.isNull()) {
        // Keep the trace geometry intact when library details expand the window.
        const auto size = background_.size().scaled(this->size(), Qt::KeepAspectRatioByExpanding);
        const QRect target((width() - size.width()) / 2, 0, size.width(), size.height());
        painter.setRenderHint(QPainter::SmoothPixmapTransform);
        painter.drawPixmap(target, background_);
    }
}
