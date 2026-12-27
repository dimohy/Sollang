"""Corrections of errors in aioquic 1.3.0 that would disturb the checks. Importing this module applies them."""
import aioquic.quic.crypto as crypto
from aioquic.quic.packet import QuicProtocolVersion
from aioquic.quic.stream import QuicStreamSender


def next_keys(context):
    """The keys after a key update; aioquic takes the label of version 1 for version 2 too (RFC 9369 3.3.2)."""
    algorithm = crypto.cipher_suite_hash(context.cipher_suite)
    label = b"quicv2 ku" if context.version == QuicProtocolVersion.VERSION_2 else b"quic ku"
    result = crypto.CryptoContext(key_phase=int(not context.key_phase))
    result.setup(cipher_suite=context.cipher_suite, version=context.version,
                 secret=crypto.hkdf_expand_label(algorithm, context.secret, label, b"", algorithm.digest_size))
    return result


get_frame = QuicStreamSender.get_frame


def get_frame_with_room(sender, max_size, max_offset=None):
    """aioquic forgets the end of a stream when it has no more data and the packet has no room for the frame."""
    return None if max_size < 0 else get_frame(sender, max_size, max_offset)


crypto.next_key_phase = next_keys
QuicStreamSender.get_frame = get_frame_with_room
