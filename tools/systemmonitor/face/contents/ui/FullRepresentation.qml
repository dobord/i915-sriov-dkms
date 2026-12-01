// SPDX-License-Identifier: MIT
import QtQuick
import QtQuick.Controls
import QtQuick.Layouts
import org.kde.kirigami as Kirigami
import org.kde.ksysguard.sensors as Sensors
import org.kde.ksysguard.faces as Faces

Faces.SensorFace {
    id: root
    Layout.minimumWidth: Kirigami.Units.gridUnit * 18
    Layout.minimumHeight: contentItem.implicitHeight + Kirigami.Units.largeSpacing * 2
    contentItem: ColumnLayout {
        spacing: Kirigami.Units.smallSpacing
        Kirigami.Heading {
            Layout.fillWidth: true
            text: root.controller.title
            level: 2
            wrapMode: Text.Wrap
            visible: root.controller.showTitle
        }
        Repeater {
            model: root.controller.highPrioritySensorIds
            RowLayout {
                id: row
                required property string modelData
                Layout.fillWidth: true
                Layout.fillHeight: false
                spacing: Kirigami.Units.largeSpacing
                Sensors.Sensor {
                    id: sensor
                    sensorId: row.modelData
                    updateRateLimit: 1000
                }
                Label {
                    Layout.fillWidth: true
                    Layout.preferredWidth: 4
                    text: root.controller.sensorLabels[row.modelData] || sensor.name
                    wrapMode: Text.Wrap
                    opacity: 0.8
                }
                Label {
                    Layout.fillWidth: true
                    Layout.preferredWidth: 5
                    horizontalAlignment: Text.AlignRight
                    wrapMode: Text.Wrap
                    text: {
                        if (row.modelData.endsWith("/engine_utilization_pct"))
                            return "Не поддерживается";
                        if (sensor.status !== Sensors.Sensor.Ready)
                            return "Нет данных";
                        if (typeof sensor.value === "number" && !isFinite(sensor.value))
                            return "Нет данных";
                        if (typeof sensor.value === "number" && sensor.unit === 0
                            && Number.isInteger(sensor.value))
                            return sensor.value.toLocaleString(Qt.locale(), "f", 0);
                        return typeof sensor.value === "string" ? sensor.value : sensor.formattedValue;
                    }
                }
            }
        }
        Item {
            Layout.fillHeight: true
        }
    }
}
