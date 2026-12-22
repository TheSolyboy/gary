import GaryKit
import SwiftUI
import UIKit

/// The text of a composer (the chat's and Home's): a text view, so the edit menu offers Paste
/// for a picture on the clipboard too, not only for text as a SwiftUI TextField does. A pasted
/// picture becomes a pending file (`onImages`), text goes in as always. It grows from one line
/// to `maxLines`, then scrolls; Return makes a new line. A link that is typed or pasted turns
/// blue, so it is plain that Gary reads it as a link.
struct ComposerField: UIViewRepresentable {
    let placeholder: String
    @Binding var text: String
    @Binding var focused: Bool
    var maxLines = 6
    var identifier: String
    /// The theme's paint, read where the composer is made, so a new theme reaches the text view.
    var look = Look.shared.stamp
    let onImages: ([UIImage]) -> Void

    func makeUIView(context: Context) -> PasteTextView {
        let view = PasteTextView(frame: .zero, textContainer: nil)
        view.delegate = context.coordinator
        view.font = Typeface.bodyUI
        view.adjustsFontForContentSizeCategory = true
        view.textColor = UIColor(Palette.text)
        view.tintColor = UIColor(Palette.orange)
        view.backgroundColor = .clear
        view.textContainerInset = .zero
        view.textContainer.lineFragmentPadding = 0
        view.isScrollEnabled = false
        view.setContentCompressionResistancePriority(.defaultLow, for: .horizontal)
        view.setContentHuggingPriority(.defaultLow, for: .horizontal)
        view.placeholder = placeholder
        view.accessibilityIdentifier = identifier
        view.text = text
        view.refreshPlaceholder()
        view.paintLinks()
        context.coordinator.look = look
        return view
    }

    func updateUIView(_ view: PasteTextView, context: Context) {
        context.coordinator.parent = self
        view.onImages = onImages
        view.placeholder = placeholder
        view.accessibilityIdentifier = identifier
        // another theme: its font and colours
        if context.coordinator.look != look {
            context.coordinator.look = look
            view.font = Typeface.bodyUI
            view.tintColor = UIColor(Palette.orange)
            view.repaint()
        }
        // the voice button, a draft or a send changed the text from outside
        if view.text != text, view.markedTextRange == nil {
            view.text = text
            view.refreshPlaceholder()
            view.paintLinks()
        }
        if !focused, view.isFirstResponder {
            view.resignFirstResponder()
        } else if #available(iOS 26, *), focused, !view.isFirstResponder, view.window != nil {
            // Not on iOS 18: UIKit starts editing on tap, and reapplying stale focus here can
            // reopen the keyboard as the side bar appears.
            view.becomeFirstResponder()
        }
    }

    func sizeThatFits(_ proposal: ProposedViewSize, uiView view: PasteTextView, context: Context) -> CGSize? {
        let width = proposal.width.flatMap { $0.isFinite ? $0 : nil } ?? max(view.bounds.width, 120)
        let font = view.font ?? Typeface.bodyUI
        let limit = ceil(font.lineHeight * CGFloat(maxLines))
        let fits = view.sizeThatFits(CGSize(width: width, height: .greatestFiniteMagnitude)).height
        let height = max(ceil(font.lineHeight), min(ceil(fits), limit))
        let scrolls = fits > limit + 0.5
        if view.isScrollEnabled != scrolls { view.isScrollEnabled = scrolls }
        return CGSize(width: width, height: height)
    }

    func makeCoordinator() -> Coordinator { Coordinator(parent: self) }

    @MainActor
    final class Coordinator: NSObject, UITextViewDelegate {
        var parent: ComposerField
        /// The theme stamp the text view was last painted for.
        var look = 0

        init(parent: ComposerField) {
            self.parent = parent
        }

        func textViewDidChange(_ textView: UITextView) {
            parent.text = textView.text
            (textView as? PasteTextView)?.refreshPlaceholder()
            (textView as? PasteTextView)?.paintLinks()
            textView.invalidateIntrinsicContentSize()
            if textView.isScrollEnabled { textView.scrollRangeToVisible(textView.selectedRange) }
        }

        func textViewDidBeginEditing(_ textView: UITextView) {
            if !parent.focused { parent.focused = true }
        }

        func textViewDidEndEditing(_ textView: UITextView) {
            if parent.focused { parent.focused = false }
        }
    }
}

/// A text view whose Paste also takes pictures: the edit menu offers Paste when the clipboard
/// has a picture or text, and a picture goes to `onImages` instead of into the text.
final class PasteTextView: UITextView {
    var onImages: (([UIImage]) -> Void)?
    private let placeholderLabel = UILabel()

    var placeholder: String {
        get { placeholderLabel.text ?? "" }
        set {
            guard placeholderLabel.text != newValue else { return }
            placeholderLabel.text = newValue
            accessibilityLabel = newValue
        }
    }

    override init(frame: CGRect, textContainer: NSTextContainer?) {
        super.init(frame: frame, textContainer: textContainer)
        placeholderLabel.font = Typeface.bodyUI
        placeholderLabel.adjustsFontForContentSizeCategory = true
        placeholderLabel.textColor = UIColor(Palette.dim)
        placeholderLabel.numberOfLines = 1
        placeholderLabel.isAccessibilityElement = false
        addSubview(placeholderLabel)
    }

    required init?(coder: NSCoder) {
        fatalError("init(coder:) is not used")
    }

    /// The theme changed: the placeholder's and the text's colours and font again.
    func repaint() {
        placeholderLabel.font = Typeface.bodyUI
        placeholderLabel.textColor = UIColor(Palette.dim)
        textColor = UIColor(Palette.text)
        paintLinks()
        setNeedsLayout()
    }

    func refreshPlaceholder() {
        placeholderLabel.isHidden = !text.isEmpty
    }

    /// Colour the links in the text blue and everything else as text. Only colours change: the
    /// words, the caret and the selection stay as they are. Left alone while a keyboard is still
    /// composing a character (marked text).
    func paintLinks() {
        guard markedTextRange == nil else { return }
        let plain = UIColor(Palette.text)
        let whole = NSRange(location: 0, length: textStorage.length)
        textStorage.beginEditing()
        textStorage.addAttribute(.foregroundColor, value: plain, range: whole)
        for range in linkRanges(text) where NSMaxRange(range) <= textStorage.length {
            textStorage.addAttribute(.foregroundColor, value: UIColor(Palette.link), range: range)
        }
        textStorage.endEditing()
        // what is typed next, right after a link, is text again
        typingAttributes[.foregroundColor] = plain
    }

    override func layoutSubviews() {
        super.layoutSubviews()
        let x = textContainerInset.left + textContainer.lineFragmentPadding
        let width = max(0, bounds.width - x - textContainerInset.right - textContainer.lineFragmentPadding)
        placeholderLabel.frame = CGRect(
            x: x, y: textContainerInset.top, width: width, height: ceil(placeholderLabel.font.lineHeight))
    }

    override func canPerformAction(_ action: Selector, withSender sender: Any?) -> Bool {
        if action == #selector(UIResponderStandardEditActions.paste(_:)) {
            let board = UIPasteboard.general
            return pasteAction(hasImages: board.hasImages, hasStrings: board.hasStrings) != .nothing
        }
        return super.canPerformAction(action, withSender: sender)
    }

    override func paste(_ sender: Any?) {
        let board = UIPasteboard.general
        if pasteAction(hasImages: board.hasImages, hasStrings: board.hasStrings) == .attach,
            let images = board.images, !images.isEmpty, let onImages
        {
            onImages(images)
            return
        }
        super.paste(sender)
    }
}
