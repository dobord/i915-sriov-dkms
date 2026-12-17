// SPDX-License-Identifier: MIT
import QtQuick
import QtQuick.Controls
import QtQuick.Layouts
import org.kde.kirigami as Kirigami
import org.kde.ksysguard.sensors as Sensors
import org.kde.ksysguard.faces as Faces
import org.kde.quickcharts as Charts

Faces.SensorFace {
    id: root
    Layout.minimumWidth: Kirigami.Units.gridUnit * 7
    Layout.minimumHeight: Kirigami.Units.gridUnit * 7

    component Reading: Sensors.Sensor {
        updateRateLimit: 1000
        readonly property bool valid: status === Sensors.Sensor.Ready &&
            typeof value === "number" && isFinite(value) && value > 0
    }
    Reading { id: power; sensorId: "intel_sriov/platform/psys_w" }
    Reading { id: limit; sensorId: "intel_sriov/platform/pl1_w" }
    Reading { id: percent; sensorId: "intel_sriov/platform/pl1_pct" }
    readonly property bool available: power.valid && limit.valid && percent.valid
    readonly property bool over: available && percent.value > 100

    Kirigami.Heading {
        id: heading
        width: parent.width
        horizontalAlignment: Text.AlignHCenter
        elide: Text.ElideRight
        level: 2
        text: root.controller.title
        visible: root.controller.showTitle
    }

    Charts.PieChart {
        readonly property real topSpace: heading.visible ? heading.height + Kirigami.Units.largeSpacing : 0
        anchors.centerIn: parent
        anchors.verticalCenterOffset: topSpace / 2
        width: Math.min(parent.width, Math.max(0, parent.height - topSpace))
        height: width
        thickness: Kirigami.Units.largeSpacing
        smoothEnds: true
        fromAngle: -180
        toAngle: 180
        range { automatic: false; from: 0; to: 1 }
        backgroundColor: Kirigami.ColorUtils.linearInterpolation(Kirigami.Theme.backgroundColor, Kirigami.Theme.textColor, 0.1)
        colorSource: Charts.ArraySource { array: [root.over ? Kirigami.Theme.negativeTextColor : "#27ae87"] }
        valueSources: Charts.ArraySource { array: [root.available ? Math.min(1, percent.value / 100) : 0] }

        Column {
            anchors.centerIn: parent
            spacing: 2
            Label {
                anchors.horizontalCenter: parent.horizontalCenter
                visible: root.available
                text: root.available ? power.value.toLocaleString(Qt.locale(), "f", 1) + " Вт" : ""
            }
            Label {
                anchors.horizontalCenter: parent.horizontalCenter
                font.bold: true
                color: root.over ? Kirigami.Theme.negativeTextColor : Kirigami.Theme.textColor
                text: root.available ? percent.value.toLocaleString(Qt.locale(), "f", 1) + " %" : "Нет данных"
            }
            Label {
                anchors.horizontalCenter: parent.horizontalCenter
                visible: root.available
                font: Kirigami.Theme.smallFont
                opacity: 0.85
                text: root.available ? "PL1: " + limit.value.toLocaleString(Qt.locale(), "f", 1) + " Вт" : ""
            }
        }
    }
}
