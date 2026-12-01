package ws.fabricmod.networksocket.protocol;

import java.nio.charset.StandardCharsets;
import java.util.Arrays;

/**
 * Plaintext fixed 64-byte frame codec.
 *
 * <p>Frame layout:</p>
 * <pre>
 * [ UTF-8 plaintext ... ][ '\n' padding ... ] = 64 bytes
 * </pre>
 *
 * <p>The application plaintext is UTF-8 encoded and padded with newlines to exactly
 * {@link ProtocolConstants#PLAINTEXT_SIZE} bytes. A plaintext that exactly fills the
 * frame has no padding newline. The receiver reads exactly 64 bytes, treats the first
 * newline as the end of the message, and requires every byte after it to be a newline.</p>
 *
 * <p>There is no encryption, no authentication tag and no trailing frame marker: the
 * length alone delimits a frame.</p>
 */
public final class FrameCodec {
    private static final byte PAD = ProtocolConstants.PAD;

    private FrameCodec() {
    }

    /**
     * Encodes one application message into exactly 64 bytes.
     *
     * @throws ProtocolException if the UTF-8 plaintext exceeds 64 bytes or is empty
     */
    public static byte[] encode(String plaintext) throws ProtocolException {
        if (plaintext == null) {
            throw new ProtocolException("plaintext must not be null");
        }
        byte[] raw = plaintext.getBytes(StandardCharsets.UTF_8);
        if (raw.length == 0) {
            throw new ProtocolException("plaintext is empty");
        }
        if (raw.length > ProtocolConstants.PLAINTEXT_SIZE) {
            throw new ProtocolException("plaintext is " + raw.length + " bytes, exceeding the "
                    + ProtocolConstants.PLAINTEXT_SIZE + "-byte limit");
        }

        byte[] frame = new byte[ProtocolConstants.FRAME_SIZE];
        Arrays.fill(frame, PAD);
        System.arraycopy(raw, 0, frame, 0, raw.length);
        return frame;
    }

    /**
     * Reverses {@link #encode(String)} and removes the newline padding. A plaintext that
     * exactly fills all 64 bytes has no padding newline.
     */
    public static String decode(byte[] frame) throws ProtocolException {
        if (frame == null || frame.length != ProtocolConstants.FRAME_SIZE) {
            throw new ProtocolException("frame must be exactly " + ProtocolConstants.FRAME_SIZE + " bytes");
        }

        int end = 0;
        while (end < frame.length && frame[end] != PAD) {
            end++;
        }
        if (end == 0) {
            throw new ProtocolException("plaintext is empty");
        }
        for (int i = end; i < frame.length; i++) {
            if (frame[i] != PAD) {
                throw new ProtocolException("invalid plaintext padding");
            }
        }
        return new String(frame, 0, end, StandardCharsets.UTF_8);
    }
}