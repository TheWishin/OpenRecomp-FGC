import QtQuick

// A passive, shell-owned notification. Only explicit review owns controller input.
Item {
    id: popup
    required property var root
    readonly property var offers: root.v.globalOffers || []
    readonly property var offer: offers.filter(row => row.focused)[0] || (offers.length ? offers[0] : ({}))
    readonly property color accent: Theme.readableAccent(offer.accent || root.v.accent)
    readonly property bool fullMatchVisible: offer.kind === "match" && root.v.screen === "hub"
        && (root.v.online || {}).phase === "matched" && (root.v.matchVersus || {}).gameId === offer.game
        && !root.v.overlay && !(root.v.mainMenu || {}).show && !offer.focused
    visible: offers.length > 0 && !fullMatchVisible
    readonly property real acceptWidth: Math.max(100, acceptText.width + 32 + acceptButton.glyphWidth)
    readonly property real declineWidth: Math.max(100, declineText.width + 32 + declineButton.glyphWidth)
    readonly property real reviewWidth: Math.max(100, reviewText.width + 32)
    readonly property real actionWidth: acceptWidth + declineWidth + reviewWidth + 24
    readonly property bool hasDeadline: typeof offer.seconds === "number" && isFinite(offer.seconds)
    width: Math.min(parent.width - 64, Math.max(actionWidth + 48,
        Math.min(720, title.implicitWidth + (countdown.visible ? countdown.implicitWidth + 12 : 0) + 48),
        Math.min(720, nameText.width + 128)))
    height: content.height + 32
    anchors.centerIn: parent
    property real entryOffset: 0
    transform: Translate { y: popup.entryOffset }
    onVisibleChanged: if (visible && !root.reducedMotion) offerEntry.restart()
    Component.onCompleted: if (visible && !root.reducedMotion) offerEntry.restart()
    ParallelAnimation {
        id: offerEntry
        NumberAnimation { target: popup; property: "entryOffset"; from: 20; to: 0; duration: 160; easing.type: Easing.OutCubic }
        NumberAnimation { target: popup; property: "opacity"; from: .6; to: 1; duration: 160; easing.type: Easing.OutCubic }
    }
    Connections {
        target: popup.root
        function onReducedMotionChanged() {
            if (popup.root.reducedMotion) { offerEntry.stop(); popup.entryOffset = 0; popup.opacity = 1 }
        }
    }
    TextMetrics { id: acceptText; font.family: "IBM Plex Sans"; font.pixelSize: Theme.onlinePx(16); text: popup.offer.acceptLabel || "" }
    TextMetrics { id: declineText; font.family: "IBM Plex Sans"; font.pixelSize: Theme.onlinePx(16); text: popup.offer.declineLabel || "" }
    TextMetrics { id: reviewText; font.family: "IBM Plex Sans"; font.pixelSize: Theme.onlinePx(16); text: popup.offer.reviewLabel || "" }
    TextMetrics { id: nameText; font.family: "Big Shoulders"; font.weight: Font.Black; font.pixelSize: Theme.onlinePx(28); text: popup.offer.name || "" }
    Repeater {
        model: Math.min(2, Math.max(0, popup.offers.length - 1))
        Rectangle {
            required property int index
            x: 8 * (index + 1); y: -6 * (index + 1)
            width: popup.width - x * 2; height: popup.height
            color: Theme.raised; border.color: Theme.border; radius: 6
        }
    }
    Rectangle { anchors.fill: parent; color: Theme.card; radius: 6; border.width: popup.offer.focused ? Theme.focusWidth : 2; border.color: popup.offer.focused ? Theme.focus : popup.accent }
    Rectangle { x: 0; y: 0; width: 6; height: parent.height; color: popup.accent }
    Column {
        id: content; x: 24; y: 16; width: parent.width - 48; spacing: 8
        Row {
            width: parent.width; spacing: 12
            OnlineStyle.SectionHeader { id: title; width: parent.width - (countdown.visible ? countdown.width + 12 : 0); text: (popup.offer.gameShort || "") + " · " + (popup.offer.title || "") }
            OnlineStyle.Value { id: countdown; objectName: "globalOfferCountdown"; visible: !!text; width: visible ? implicitWidth : 0; horizontalAlignment: Text.AlignRight; text: popup.hasDeadline ? popup.offer.countdown || "" : ""; Accessible.role: Accessible.StaticText }
        }
        Row {
            width: parent.width; spacing: 12
            Column {
                visible: popup.offer.kind === "match"; width: visible ? (parent.width - 80) / 2 : 0; spacing: 4
                FighterPortrait { objectName: "offerOwnPortrait"; width: 64; height: 64; source: popup.offer.selfArt || "" }
                OnlineStyle.FieldLabel { width: parent.width; text: popup.offer.selfName || "" }
                OnlineStyle.Value { width: parent.width; text: popup.offer.selfRank || "" }
            }
            OnlineStyle.PageTitle { visible: popup.offer.kind === "match"; width: visible ? 56 : 0; text: popup.offer.versus || ""; horizontalAlignment: Text.AlignHCenter }
            Row {
                width: popup.offer.kind === "match" ? (parent.width - 80) / 2 : parent.width; spacing: 16
                FighterPortrait { objectName: "offerPeerPortrait"; width: 64; height: 64; source: popup.offer.art || ""; mirrored: true }
                Column {
                    width: parent.width - 80; spacing: 4
                    OnlineStyle.PageTitle { width: parent.width; text: popup.offer.name || ""; Accessible.name: text }
                    Row {
                        width: parent.width; spacing: 8
                        Image { visible: !!popup.offer.plate; source: popup.offer.plate || ""; width: visible ? 100 : 0; height: 26; fillMode: Image.PreserveAspectFit }
                        OnlineStyle.Value { width: parent.width - (popup.offer.plate ? 108 : 0); text: [popup.offer.rank || "", popup.offer.rating || ""].filter(t => t).join(" · ") }
                    }
                }
            }
        }
        PeerPing { objectName: "globalOfferPing"; connection: popup.offer.connection || ({}); ink: Theme.text; dim: Theme.border }
        OnlineStyle.HelpText { width: parent.width; text: (popup.offer.details || []).map(r => r.k + ": " + r.v).join(" · "); visible: !!text; maximumLineCount: 3; elide: Text.ElideRight }
        OnlineStyle.HelpText { width: parent.width; text: popup.offer.status || popup.offer.hint || ""; maximumLineCount: 2; elide: Text.ElideRight }
        Row {
            width: parent.width; spacing: 12
            OnlineStyle.PrimaryButton {
                id: acceptButton; objectName: "globalOfferAccept"; width: (parent.width - 24) * popup.acceptWidth / (popup.actionWidth - 24); maxW: width; height: Math.max(Theme.target(64), captionHeight + 20)
                b: ({label: popup.offer.acceptLabel || "", disabled: !!popup.offer.disabled, focused: !!popup.offer.focused})
                glyph: popup.root.v.confirmInk || ({})
                accent: popup.accent; onActivated: popup.root.backend.respondOffer(popup.offer.identity, true)
            }
            OnlineStyle.SecondaryButton {
                id: declineButton; objectName: "globalOfferDecline"; width: (parent.width - 24) * popup.declineWidth / (popup.actionWidth - 24); maxW: width; height: Math.max(Theme.target(64), captionHeight + 20)
                b: ({label: popup.offer.declineLabel || "", disabled: !!popup.offer.disabled})
                glyph: popup.root.v.backG || ({})
                onActivated: popup.root.backend.respondOffer(popup.offer.identity, false)
            }
            OnlineStyle.SecondaryButton {
                objectName: "globalOfferReview"; width: (parent.width - 24) * popup.reviewWidth / (popup.actionWidth - 24); maxW: width; height: Math.max(Theme.target(64), captionHeight + 20)
                b: ({label: popup.offer.reviewLabel || ""}); onActivated: popup.root.backend.press("offers")
            }
        }
    }
}
