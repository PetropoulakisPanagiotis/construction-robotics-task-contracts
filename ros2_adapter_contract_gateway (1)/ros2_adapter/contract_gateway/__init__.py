"""Optional contract-aware mapping for the existing Kafka/ROS 2 adapter.

This package does not own ROS, Kafka or contract schemas. It is imported only
when CONTRACT_CONFIG is set, so the existing bridge remains usable without it.
"""
