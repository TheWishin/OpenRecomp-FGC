import QtQuick

// Keep only the visible page alive. Initial properties are set before its bindings run. A page is made in one go (about
// 40 ms): one that loads in slices is torn down half made when the player is faster, which crashed (test_page_change).
Loader {
    id: loader
    objectName: "pageLoader"
    required property var root
    required property string page
    property string pageName: ""
    asynchronous: false
    visible: active
    function loadPage() {
        if (active && page) setSource(page, {root: root, objectName: pageName})
    }
    onActiveChanged: loadPage()
    onLoaded: if (!root.reducedMotion) reveal.restart()
    Component.onCompleted: loadPage()
    ParallelAnimation {
        id: reveal
        NumberAnimation { target: loader; property: "opacity"; from: 0.65; to: 1; duration: 150; easing.type: Easing.OutCubic }
        NumberAnimation { target: loader.item; property: "y"; from: 16; to: 0; duration: 150; easing.type: Easing.OutCubic }
    }
    Connections {
        target: loader.root
        function onReducedMotionChanged() {
            if (loader.root.reducedMotion) {
                reveal.stop()
                loader.opacity = 1
                if (loader.item) { loader.item.opacity = 1; loader.item.y = 0 }
            }
        }
    }
    Rectangle {
        objectName: "pageLoadState"
        visible: loader.active && (loader.status === Loader.Loading || loader.status === Loader.Error)
        x: 24; y: 18; width: parent.width - 48; height: 150
        color: Theme.card; border.width: 1; border.color: loader.root.line
        Rectangle { x: 0; y: 24; width: 5; height: parent.height - 48; color: Theme.readableAccent(loader.root.v.accent) }
        Text {
            objectName: "pageLoadMessage"
            x: 36; y: 28; width: parent.width - 72; height: parent.height - 56
            textFormat: Text.PlainText
            text: loader.status === Loader.Error ? loader.root.v.loadError : loader.root.v.loading
            color: loader.root.muted; font.family: loader.root.sans; font.pixelSize: Theme.px(24)
            wrapMode: Text.Wrap; verticalAlignment: Text.AlignVCenter
        }
    }
}
