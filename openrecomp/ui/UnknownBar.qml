import QtQuick

// Progress nobody can measure. A light runs along the track while the window shows; with reduced motion, or while
// nothing may move, evenly spaced dashes stand still. Never a bar of one length: that reads as a percentage.
Item {
    id: bar
    property color tint: "#E6B450"
    property bool moving: !Theme.reducedMotion
    clip: true
    Rectangle {
        id: runner
        objectName: "unknownBarSweep"
        visible: bar.moving
        height: parent.height; width: parent.width * 0.28; color: bar.tint
        NumberAnimation on x { running: runner.visible; loops: Animation.Infinite; from: -runner.width; to: bar.width; duration: 1600 }
    }
    Row {
        objectName: "unknownBarStill"
        visible: !bar.moving
        height: parent.height; spacing: Math.max(4, bar.height * 2)
        Repeater {
            model: bar.moving ? 0 : Math.ceil(bar.width / (2 * Math.max(4, bar.height * 2)))
            Rectangle { width: Math.max(4, bar.height * 2); height: bar.height; color: bar.tint; opacity: 0.7 }
        }
    }
}
