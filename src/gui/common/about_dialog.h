// SPDX-License-Identifier: BSD-2-Clause
#pragma once

#include <QDialog>
#include <QPixmap>

class AboutDialog : public QDialog {
public:
    AboutDialog(const QString &name, const QString &icon,
                const QString &description, const QString &features,
                const QString &details = {}, QWidget *parent = nullptr);

protected:
    void paintEvent(QPaintEvent *event) override;

private:
    QPixmap background_;
};
