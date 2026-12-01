package ws.fabricmod.networksocket.protocol;

/**
 * Wire-level constants shared by the client and the reference server.
 */
public final class ProtocolConstants {
    /** Fixed TCP frame size. One frame == exactly one application message. */
    public static final int FRAME_SIZE = 64;

    /**
     * Application plaintext is UTF-8 encoded and padded with newlines to exactly this
     * size, so the receiver never needs a plaintext length field. A plaintext that fills
     * the whole frame has no padding newline.
     */
    public static final int PLAINTEXT_SIZE = FRAME_SIZE;

    /** Padding byte inside the plaintext frame. */
    public static final byte PAD = (byte) '\n';

    /**
     * Maximum configured name size in UTF-8 bytes. The widest message is
     * {@code type=request,name=<name>,power=15}: 27 fixed bytes plus the name, so a
     * 64-byte frame leaves 37 bytes for the name.
     */
    public static final int NAME_MAX_BYTES = 37;

    private ProtocolConstants() {
    }
}