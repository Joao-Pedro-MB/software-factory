import org.jetbrains.kotlin.gradle.tasks.KotlinCompile
plugins {
    kotlin("jvm") version "2.4.21"
    application
}

dependencies {
    implementation("org.xerial:sqlite-jdbc:3.54.1.0")
    implementation("org.postgresql:postgresql:42.7.15")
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

tasks.withType<KotlinCompile>().configureEach {
    doFirst {
        compilerOptions.allWarningsAsErrors.set(false)
        compilerOptions.freeCompilerArgs.set(emptyList())
    }
}
