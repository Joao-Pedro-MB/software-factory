// The full seed of the toolbox's read-only dependency cache (install.sh resolves, compiles and tests this project once, with the
// factory's init script, and keeps what Gradle downloaded). Everything a build of the stack normally needs is declared here, at
// exactly the versions guide.md tells the agent. A version that is not here is downloaded by the setup of the build that uses it.
plugins {
    kotlin("jvm") version "2.4.21"
    kotlin("plugin.serialization") version "2.4.21"
    application
}

dependencies {
    implementation("org.xerial:sqlite-jdbc:3.54.1.0")
    implementation("org.postgresql:postgresql:42.7.15")
    implementation("org.jetbrains.kotlinx:kotlinx-coroutines-core:1.11.0")
    implementation("org.jetbrains.kotlinx:kotlinx-serialization-json:1.13.0")
    implementation("org.jetbrains.kotlinx:kotlinx-datetime:0.8.0")
    implementation("com.zaxxer:HikariCP:7.1.0")
    implementation("org.apache.commons:commons-csv:1.14.1")
    implementation("org.slf4j:slf4j-api:2.0.20")
    runtimeOnly("ch.qos.logback:logback-classic:1.5.38")
    // The Postgres service (guide-postgres.md): pgjdbc above, with junixsocket as its socket factory. Both jars are needed.
    runtimeOnly("com.kohlschutter.junixsocket:junixsocket-common:2.11.1")
    runtimeOnly("com.kohlschutter.junixsocket:junixsocket-native-common:2.11.1")

    testImplementation(platform("org.junit:junit-bom:5.14.5"))
    testImplementation("org.junit.jupiter:junit-jupiter")
    testImplementation(kotlin("test"))
    testImplementation("io.kotest:kotest-property:6.2.7")
    testRuntimeOnly("org.junit.platform:junit-platform-launcher")
}

application {
    mainClass.set("app.MainKt")
}

tasks.test {
    useJUnitPlatform()
}
