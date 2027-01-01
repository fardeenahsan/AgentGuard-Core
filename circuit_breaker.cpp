#include <chrono>
#include <mutex>
#include <string>

enum class State : int { CLOSED = 0, OPEN = 1, HALF_OPEN = 2 };

class CircuitBreaker {
public:
    CircuitBreaker(const char* name, int threshold, int cooldown_seconds)
        : service_name(name ? name : "service"),
          failure_threshold(threshold > 0 ? threshold : 1),
          cooldown(std::chrono::seconds(cooldown_seconds > 0 ? cooldown_seconds : 1)),
          state(State::CLOSED), failures(0), probe_in_flight(false),
          last_state_change(std::chrono::steady_clock::now()) {}

    bool allow_request() {
        std::lock_guard<std::mutex> lock(mutex_);
        if (state == State::OPEN) {
            if (std::chrono::steady_clock::now() - last_state_change < cooldown) return false;
            state = State::HALF_OPEN;
            probe_in_flight = false;
        }
        if (state == State::HALF_OPEN) {
            if (probe_in_flight) return false;
            probe_in_flight = true;
        }
        return true;
    }

    void record_success() {
        std::lock_guard<std::mutex> lock(mutex_);
        if (state == State::HALF_OPEN) {
            state = State::CLOSED;
            failures = 0;
            probe_in_flight = false;
            last_state_change = std::chrono::steady_clock::now();
        } else if (state == State::CLOSED) {
            failures = 0;
        }
    }

    void record_failure() {
        std::lock_guard<std::mutex> lock(mutex_);
        if (state == State::HALF_OPEN) { trip(); return; }
        if (state == State::CLOSED && ++failures >= failure_threshold) trip();
    }

    int get_state() {
        std::lock_guard<std::mutex> lock(mutex_);
        return static_cast<int>(state);
    }

private:
    void trip() {
        state = State::OPEN;
        probe_in_flight = false;
        last_state_change = std::chrono::steady_clock::now();
    }

    std::string service_name;
    int failure_threshold;
    std::chrono::seconds cooldown;
    State state;
    int failures;
    bool probe_in_flight;
    std::chrono::steady_clock::time_point last_state_change;
    std::mutex mutex_;
};

extern "C" {
CircuitBreaker* create_circuit_breaker(const char* name, int threshold, int cooldown_seconds) {
    return new CircuitBreaker(name, threshold, cooldown_seconds);
}
bool cb_allow_request(CircuitBreaker* cb) { return cb && cb->allow_request(); }
void cb_record_success(CircuitBreaker* cb) { if (cb) cb->record_success(); }
void cb_record_failure(CircuitBreaker* cb) { if (cb) cb->record_failure(); }
int cb_get_state(CircuitBreaker* cb) { return cb ? cb->get_state() : -1; }
void destroy_circuit_breaker(CircuitBreaker* cb) { delete cb; }
}
