package ws.fabricmod.networksocket.protocol;

/**
 * Any recoverable protocol error. Receivers must drop the offending frame and keep going.
 */
public class ProtocolException extends Exception {
    public ProtocolException(String message) {
        super(message);
    }

    public ProtocolException(String message, Throwable cause) {
        super(message, cause);
    }
}