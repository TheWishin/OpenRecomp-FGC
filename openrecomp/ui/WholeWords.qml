import QtQuick

// Text whose lines end between words: a word wider than the text's place makes the letters smaller instead of being cut
// in two. Japanese and Chinese have no spaces and break between any two characters.
Text {
    id: whole
    property int basePx: 16
    // the widest word at the full size: the place this text needs
    readonly property real widestWord: words.implicitWidth
    // the whole text on one line at the full size (implicitWidth shrinks with the letters)
    readonly property real lineWidth: line.implicitWidth
    textFormat: Text.PlainText
    wrapMode: Text.Wrap
    readonly property real room: width - leftPadding - rightPadding
    // letters do not get narrower in exact proportion: 4 % are left over. Never below 10 pixels of the screen.
    font.pixelSize: words.implicitWidth + 1 <= room ? basePx : Math.max(Math.round(Theme.onlinePx(14) * .7), Math.min(basePx, Math.floor(basePx * .96 * room / Math.max(1, words.implicitWidth))))
    Text {
        id: words
        visible: false; textFormat: Text.PlainText
        text: String(whole.text).replace(/([-–—\/])/g, "$1 ").split(/\s+/).map(w => /[　-鿿]/.test(w) ? "" : w).join("\n")
        font.family: whole.font.family; font.weight: whole.font.weight; font.capitalization: whole.font.capitalization
        font.pixelSize: whole.basePx
    }
    Text {
        id: line
        visible: false; textFormat: Text.PlainText; text: whole.text; font: words.font
    }
}
